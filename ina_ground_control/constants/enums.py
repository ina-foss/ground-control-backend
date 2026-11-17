"""
This module defines enums for the project management application.

Enums:
    - InOutEnum: Represents the two types of relations between tasks and annotations (IN/OUT).
    - MediaType: Represents the media types, such as MP4 or HLS.
    - TypePlugin: Represents the different types of plugins used within the application.
    - DisplayZone: Represents the various zones available for displaying plugins.
    - DistributionMode: Describes task distribution modes (STATIC/DYNAMIC).
    - Status: Represents the possible statuses for annotations, tasks, steps, and projects.
    - AnnotationType: Represents the types of annotations (e.g., segmentation, transcription).
    - TaskDataType: Represents data types of tasks (e.g., LDD, Amalia).
"""

from enum import Enum


class InOutEnum(str, Enum):
    """
    Enum representing the two types of relation between Task and Annotation.

    Attributes
    ----------
    IN (str): The annotation is the initial data of the task,
              which can either come from an algorithm or a previous annotation.
    OUT (str): The annotation is the result of the task, containing the user's work.
    """

    IN = "in"
    OUT = "out"


class MediaType(str, Enum):
    """
    Enum representing the different types a media can have.

    Attributes:
        MP4 (str): The media is a mp4 file.
        HLD (str): The project is a hls file.
    """

    MP4 = "mp4"
    HLS = "hls"
    MP3 = "mp3"


class TypePlugin(str, Enum):
    """
        Enum representing the different plugin types.

        Values:
            LABEL: Label plugin
            AUTOCOMPLETE: List with autocomplete functionality.
            LIST_ITEMS: Displays tags and list of items.
            SUGGESTION_LIST: Interactive suggestion block.
    .       INPUT_LABEL: Simple text input field.
    """

    LABEL = "label"  # Représente un plugin label
    AUTOCOMPLETE = "autocomplete"  # Présente une liste avec auto-complétion
    LIST_ITEMS = "listitems"  # Affiche des tags et une liste d'éléments
    SUGGESTION_LIST = "suggestionlist"  # Bloc de suggestions interactives
    INPUT_LABEL = "inputlabel"  # Affiche un champ de saisie de texte simple
    ENTITY_LIST_INPUT = "entitylistinput"  # Affiche une ligne  avec un champ de saisie simple et une liste de choix
    MULTISELECT_OPTIONS = "multiselectoptions"  # Affiche une ligne  avec un bouton qui affiche une liste a cocher et une liste deroulante
    TIMELINE_ROW = "timelinerow"  # Affiche un nouveau groupe dans les écrans implementant une vis-timeline


class DisplayZone(str, Enum):
    """
    Enum representing the different display zones available for a plugin.

    Attributes:
        BLOC (str): Represents a standalone block zone.
        SPAN_MODAL_LEFT (str): Legacy display zone representing a left-side modal.
        SPAN_MODAL_LEFT_SEGMENT (str): Legacy display zone representing a left-side modal for segment annotations.
        SPAN_MODAL_RIGHT (str): Legacy display zone representing a right-side modal.
        GROUP_MODAL (str): Legacy display zone representing a grouped modal for multiple plugins.
        SEGMENTATION_TOPIC (str): Display zone for segmentation topic annotations.
        SPAN_WORD (str): Display zone for word-level span annotations.
        SEGMENT (str): Display zone for segment-level annotations.
        SPAN_GROUP (str): Display zone for grouped span annotations.
    """

    # Legacy zones: kept because plugins configured in production still
    # reference them (dropping a value would break the existing rows).
    BLOC = "bloc"
    SPAN_MODAL_LEFT = "span_modal_left"
    SPAN_MODAL_LEFT_SEGMENT = "span_modal_left_segment"
    SPAN_MODAL_RIGHT = "span_modal_right"
    GROUP_MODAL = "group_modal"

    # should be used in next config!
    SEGMENTATION_TOPIC = "segmentation_topic"
    SPAN_WORD = "span_word"
    SEGMENT = "segment"
    SPAN_GROUP = "span_group"
    TIMELINE_GROUP = "timeline_group"
    TIMELINE_SEGMENT = "timeline_segment"


class DistributionMode(str, Enum):
    """
    Enum describing the different way of distributing task among users

    Attributes
    ----------
        STATIC (str):
        DYNAMIC (str):
    """

    STATIC = "static"
    DYNAMIC = "dynamic"


class Status(str, Enum):
    """
    Enum representing the different statuses an annotation, task, step, and project can have.
    """

    DRAFT = "draft"
    IN_PROGRESS = "in-progress"
    PENDING = "pending"
    SKIPPED = "skipped"
    DONE = "done"
    ARCHIVED = "archived"
    VERIFIED = "verified"


class AnnotationType(str, Enum):
    """
    Enum representing the different types of annotations.
    """

    SEGMENTATION = "segmentation"
    TRANSCRIPTION = "transcription"
    SPAN = "span"
    AUTO_SUMMARY = "auto-summary"
    VIDEO_SEGMENTATION = "video-segmentation"


class TaskDataType(str, Enum):
    """
    Enum representing the different datatypes of tasks.

    Attributes:
        LDD (str): The annotation type for ldd tasks.
        AMALIA (str): The annotation type for amalia tasks.
    """

    LDD = "ldd"
    AMALIA = "amalia"


class ExpirationFilter(str, Enum):
    """
    Enum representing the expiration filter applied when listing tasks.

    Attributes:
        EXPIRED (str): Only tasks whose expiration_date is before now.
        ACTIVE (str): Only tasks whose expiration_date is now/in the future or unset.
        ALL (str): No restriction on the expiration_date.
    """

    EXPIRED = "expired"
    ACTIVE = "active"
    ALL = "all"


class TaskSearchField(str, Enum):
    """
    Enum representing the task textual fields that can be searched.

    Values match the ``Task`` attribute names so they can be used directly.
    """

    NAME = "name"
    INSTRUCTION = "instruction"
    DOCUMENTATION = "documentation"


class ProjectSearchField(str, Enum):
    """
    Enum representing the project textual fields that can be searched.

    Values match the ``Project`` attribute names so they can be used directly.
    """

    TITLE = "title"
    DESCRIPTION = "description"


class ProjectSortOrder(str, Enum):
    """
    Enum representing the ordering applied to a project listing.

    Attributes:
        NEWEST_FIRST (str): Most recently created first (``created_at`` DESC).
        OLDEST_FIRST (str): Oldest created first (``created_at`` ASC).
        TITLE_ASC (str): Alphabetical on the project title (A -> Z).
        TITLE_DESC (str): Reverse alphabetical on the project title (Z -> A).
    """

    NEWEST_FIRST = "newest_first"
    OLDEST_FIRST = "oldest_first"
    TITLE_ASC = "title_asc"
    TITLE_DESC = "title_desc"


class SearchMode(str, Enum):
    """
    Enum representing how the text search is performed.

    Attributes:
        EXACT (str): SQL case-insensitive substring match (ILIKE).
        FUZZY (str): In-memory typo/accent tolerant matching.
    """

    EXACT = "exact"
    FUZZY = "fuzzy"


class SpanMode(str, Enum):
    MONO = "mono"
    MULTI = "multi"


class LaunchMode(str, Enum):
    CLICK = "click"
    CTRL_CLICK = "ctrl_click"
