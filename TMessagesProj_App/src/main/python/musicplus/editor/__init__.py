from .core import _QueueEditorCore
from .library_nav import _QueueEditorLibraryNav
from .library_views import _QueueEditorLibraryViews
from .library_ext import _QueueEditorLibraryExt
from .library_tg import _QueueEditorLibraryTg
from .library_local import _QueueEditorLibraryLocal
from .lyrics_scroll import _QueueEditorLyricsScroll
from .lyrics_share import _QueueEditorLyricsShare
from .lyrics_extra import _QueueEditorLyricsExtra
from .lyrics_full import _QueueEditorLyricsFull
from .motion_art import _QueueEditorMotionArt
from .header_select import _QueueEditorHeaderSelect
from .playback_menus import _QueueEditorPlaybackMenus
from .tinting import _QueueEditorTinting
from .cta import _QueueEditorCta
from .stats_view import _QueueEditorStats
from .xmas import _QueueEditorXmas
from .queue_search import _QueueEditorQSearch
from .sheet_kit import _QueueEditorSheetKit
from .player_popups import _QueueEditorPlayerPopups
from .swipe import _QueueEditorSwipe
from .playback_events import _QueueEditorPlaybackEvents


class _QueueEditor(
    _QueueEditorSheetKit,
    _QueueEditorPlayerPopups,
    _QueueEditorStats,
    _QueueEditorXmas,
    _QueueEditorQSearch,
    _QueueEditorPlaybackEvents,
    _QueueEditorSwipe,
    _QueueEditorCta,
    _QueueEditorTinting,
    _QueueEditorPlaybackMenus,
    _QueueEditorHeaderSelect,
    _QueueEditorLyricsExtra,
    _QueueEditorLyricsFull,
    _QueueEditorMotionArt,
    _QueueEditorLyricsShare,
    _QueueEditorLyricsScroll,
    _QueueEditorLibraryLocal,
    _QueueEditorLibraryExt,
    _QueueEditorLibraryTg,
    _QueueEditorLibraryViews,
    _QueueEditorLibraryNav,
    _QueueEditorCore,
):
    pass
