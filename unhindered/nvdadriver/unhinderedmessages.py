"""NVDA global plugin (part of Unhindered's NVDA add-on, made by Unhindered: Visual aids, Screen reader): Unhindered's
messages are said also while another program is in front.

Unhindered shows short messages over other programs (what a gesture did, "Nothing selected", a problem) and tells
screen readers through UI Automation notifications. NVDA says notifications of the program in front only, so these
were silent exactly when they matter. Notifications from Unhindered's own program are said here when another program
is in front; when Unhindered is in front, NVDA's own handling says them (nothing is said twice). Nothing else is
touched."""
import api
import globalPluginHandler
import ui

PROGRAMS = ("unhindered", "unhindered-python")      # the packaged app, and the copy of Python it runs under from source


class GlobalPlugin(globalPluginHandler.GlobalPlugin):

    def event_UIA_notification(self, obj, nextHandler, displayString=None, **kwargs):
        try:
            ours = (obj.appModule.appName or "").lower() in PROGRAMS
            front = api.getForegroundObject()
            behind = front is None or front.processID != obj.processID
        except Exception:                           # (an object that went away meanwhile: NVDA's own handling)
            ours = behind = False
        if ours and behind and displayString:
            ui.message(displayString)
            return
        nextHandler()
