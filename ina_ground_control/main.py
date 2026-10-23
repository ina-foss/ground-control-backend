"""
Ground control application, including routes, middleware, and configuration.
"""

import importlib
import inspect
import logging
import pkgutil
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.constants import REF_TEMPLATE
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from fastapi_keycloak_middleware import (
    AuthorizationMethod,
    KeycloakConfiguration,
    setup_keycloak_middleware,
)
from fastapi_keycloak_middleware.keycloak_backend import KeycloakBackend
from jwcrypto import jwk
from pydantic import BaseModel
from pydantic.errors import PydanticInvalidForJsonSchema

from ina_ground_control import get_engine, logger, settings
from ina_ground_control.constants.roles import GROUND_CONTROL, Permission
from ina_ground_control.exception.exceptions import (
    GroundControlException,
    GroundControlRequestValidationError,
)
from ina_ground_control.exception.handlers import default_exception_handler
from ina_ground_control.ina_user_admin import create_user_mapper, setup_user_admin
from ina_ground_control.ina_user_admin.config import UserAdminSettings
from ina_ground_control.routers import (
    annotations,
    management,
    medias,
    plugins,
    projects,
    resources,
    steps,
    tags,
    task_comments,
    tasks,
    users,
)
from ina_ground_control.services.telemetry_service import TelemetryService
from ina_ground_control.utils.application_helpers import mount_static_directory
from ina_ground_control.utils.prometheus import PrometheusMiddleware

request_logger = logging.getLogger("ina_ground_control.requests")

app = FastAPI(
    title=settings.application,
    version=settings.version,
    openapi_url=f"{settings.api_docs_path}/openapi.json",
    debug=settings.debug,
)

# 1.auth Load settings from environment variables (USER_ADMIN_ prefix)
settings_auth = UserAdminSettings(
    app_name=settings.application,
    role_prefix=GROUND_CONTROL,
    admin_permission=Permission.ACCESS_CONTROL.value,
    database_url=(
        f"{settings.db_server}://{settings.db_username}:{settings.db_password}"
        f"@{settings.db_hostname}:{settings.db_port}/{settings.db_database}"
    ),
    keycloak_url=settings.sso_url,
    keycloak_realm=settings.sso_realm,
    keycloak_client_id=settings.sso_client_id,
    router_prefix="",  # adjust if your API is mounted under a prefix
    create_tables=False,  # set False in production if using Alembic
    auto_create_user=True,  # Auto create user
)
setup_user_admin(app, settings_auth)

# Set up Keycloak
# `validation_options` est transmis a `jwt.JWT` de jwcrypto. Fournir
# `check_claims` desactive le controle temporel par defaut de `exp`/`nbf`, il
# faut donc redeclarer `exp` explicitement (None = verifie contre l'heure
# courante avec la tolerance par defaut).
token_validation_options: dict[str, Any] = {"algs": ["RS256", "ES256"]}
if settings.sso_verify_aud:
    token_validation_options["check_claims"] = {
        "aud": settings.sso_audience,
        "exp": None,
    }

keycloak_config = KeycloakConfiguration(
    url=settings.sso_url,
    realm=settings.sso_realm,
    client_id=settings.sso_client_id,
    client_secret=settings.sso_client_secret,
    claims=[
        "sub",
        "email",
        "given_name",
        "family_name",
        "preferred_username",
        "openid",
    ],
    reject_on_missing_claim=False,
    verify=True,
    authorization_method=AuthorizationMethod.NONE,
    use_introspection_endpoint=False,
    swagger_client_id=settings.sso_client_id,
    validation_options=token_validation_options,
)


# fastapi-keycloak-middleware (jusqu'a 1.6.0) ne recupere que la cle RSA
# historique du realm via `public_key()`. Cela casse les realms qui signent
# leurs tokens avec une autre cle (EC/ES256 par exemple) : jwcrypto tente alors
# de verifier une signature ES256 avec une cle RSA et leve
# `InvalidJWSOperation('Algorithm not allowed')`.
# On surcharge le chargement de cle pour renvoyer le JWKSet complet du realm,
# afin que jwcrypto selectionne la bonne cle de signature par `kid`
# (fonctionne pour RS256 comme pour ES256).
def _get_realm_jwkset(self: KeycloakBackend) -> jwk.JWKSet:
    keyset = jwk.JWKSet()
    for cert in self.keycloak_openid.certs()["keys"]:
        keyset.add(jwk.JWK(**cert))
    return keyset


# pylint: disable-next=protected-access
KeycloakBackend._get_public_key = _get_realm_jwkset  # type: ignore[method-assign]

setup_keycloak_middleware(
    app,
    keycloak_configuration=keycloak_config,
    exclude_patterns=[
        "/management/*",
        "/docs",
        "/gen_docs/*",
        "/openapi.json",
        "/redoc",
        "/static/*",
    ],
    user_mapper=create_user_mapper(app),
)

# Add router
app.include_router(users.router)
app.include_router(projects.router)
app.include_router(tasks.router)
app.include_router(annotations.router)
app.include_router(resources.router)
app.include_router(medias.router)
app.include_router(plugins.router)
app.include_router(steps.router)
app.include_router(tags.router)
app.include_router(task_comments.router)
app.include_router(management.router)
# Setting metrics middleware
app.add_middleware(PrometheusMiddleware, project=settings.otel_project)

# Mount the static directories
mount_static_directory(app, "/static", "static", "static")
app.servers = [
    {"url": f"http://{settings.server_host}:{settings.server_port}"}  # NOSONAR
]

# Add CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_credentials=settings.cors_allow_credentials,
    allow_methods=settings.cors_allow_methods,
    allow_headers=settings.cors_allow_headers,
    expose_headers=settings.cors_expose_headers,
)


@app.middleware("http")
async def log_user(request: Request, call_next):
    """
    Log each API request as a structured line, with the user's full `user_email`.
    Feeds the "active users" panel of the functional dashboard. Probes and
    scrapes are skipped.
    """
    response = await call_next(request)
    if request.url.path.startswith("/management/"):
        return response
    user = request.scope.get("user", {})
    if isinstance(user, dict):
        user_email = user.get("email")
    else:
        user_email = getattr(user, "email", None)
    request_logger.info(
        "%s %s %s",
        request.method,
        request.url.path,
        response.status_code,
        extra={
            "user_email": user_email or "unknown",
            "http_method": request.method,
            "http_path": request.url.path,
            "http_status": response.status_code,
        },
    )
    return response


app.add_exception_handler(GroundControlException, default_exception_handler)
app.add_exception_handler(
    GroundControlRequestValidationError, default_exception_handler
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    logger.error(
        "422 Unprocessable Entity on %s %s — errors: %s",
        request.method,
        request.url.path,
        exc.errors(),
    )
    return JSONResponse(status_code=422, content={"detail": exc.errors()})


SCHEMAS_PACKAGE = "ina_ground_control.schemas"


def add_all_schemas(openapi_schema: dict) -> None:
    """
    Expose every Pydantic model declared in `ina_ground_control.schemas`
    (and its subpackages) under `components.schemas`, including the models
    that are not referenced by any route.
    """
    schemas = openapi_schema["components"].setdefault("schemas", {})
    package = importlib.import_module(SCHEMAS_PACKAGE)

    for module_info in pkgutil.walk_packages(
        package.__path__, prefix=f"{SCHEMAS_PACKAGE}."
    ):
        module = importlib.import_module(module_info.name)
        for _, model in inspect.getmembers(module, inspect.isclass):
            # Only models declared in this very module, to skip the ones
            # simply imported from elsewhere (pydantic, other modules, ...)
            if not issubclass(model, BaseModel) or model.__module__ != module.__name__:
                continue
            try:
                model_schema = model.model_json_schema(ref_template=REF_TEMPLATE)
            except PydanticInvalidForJsonSchema:
                logger.warning(
                    "Skipping %s.%s: no JSON schema can be generated",
                    module.__name__,
                    model.__name__,
                )
                continue
            # Nested models are referenced as `#/components/schemas/<Model>`,
            # so their definitions are hoisted next to the model itself.
            for name, definition in model_schema.pop("$defs", {}).items():
                schemas.setdefault(name, definition)
            # `setdefault`: never override a schema already built by FastAPI
            # from the routes, it may carry route-specific tweaks.
            schemas.setdefault(model.__name__, model_schema)


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema

    try:
        # Generate the base schema
        openapi_schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
        )

        # Add components if missing
        if "components" not in openapi_schema:
            openapi_schema["components"] = {}

        # Add every schema of ina_ground_control.schemas
        add_all_schemas(openapi_schema)

        # Add securitySchemes if missing
        if "securitySchemes" not in openapi_schema["components"]:
            openapi_schema["components"]["securitySchemes"] = {}

        # Add custom openId security scheme
        openapi_schema["components"]["securitySchemes"]["openid"] = {
            "type": "openIdConnect",
            "openIdConnectUrl": settings.sso_url
            + "/realms/"
            + settings.sso_realm
            + "/.well-known/openid-configuration",
        }

        # Apply openId securitySchemes on every routes
        openapi_schema["security"] = [{"openid": ["admin"]}]

        app.openapi_schema = openapi_schema  # Cache the schema
        return app.openapi_schema
    except Exception as e:
        logger.error("Error generating OpenAPI schema: %s", str(e))
        raise


app.openapi = custom_openapi  # type: ignore[method-assign]
# Initialize Telemetry Service
telemetry = TelemetryService(
    app, sql_alchemy_engine=get_engine(str(settings.get_db_connection_string()))
)
