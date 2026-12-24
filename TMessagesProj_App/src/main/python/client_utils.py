"""Minimal client_utils shim for Music+ in ToolGram."""
from java import jclass


def get_last_fragment():
    try:
        return jclass("org.telegram.ui.LaunchActivity").getSafeLastFragment()
    except Exception:
        return None


def get_media_controller():
    try:
        return jclass("org.telegram.messenger.MediaController").getInstance()
    except Exception:
        return None
