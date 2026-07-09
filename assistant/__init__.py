# Import paresseux : la console agent peut importer assistant.handoff
# sans tirer google-genai (nécessaire seulement pour ZamaAssistant).
def __getattr__(name):
    if name == "ZamaAssistant":
        from .engine import ZamaAssistant
        return ZamaAssistant
    raise AttributeError(name)


__all__ = ["ZamaAssistant"]
