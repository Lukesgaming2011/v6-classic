"""Narrow shortcut for an explicit local-image brightness request."""
import re

def explicitly_requests_darken(query):
    text=str(query or '').casefold()
    if re.search(r"\b(?:never|don't|do not|didn't|did not|without)\b|\bwhy\b",text):
        return False
    return bool(re.search(r'\b(?:darken|dim)\s+(?:it|this|that|the|my|an?|image|photo|picture)\b|'
                          r'\b(?:make|turn)\b[^.!?\n]{0,65}\bdarker\b|'
                          r'\b(?:lower|reduce|turn down)\b[^.!?\n]{0,40}\bbrightness\b',text)) or bool(parse(text))


def parse(query):
    paths=re.findall(r'["\']([A-Za-z]:[\\/][^"\']+\.(?:png|jpe?g|webp|bmp|tiff?))["\']',query,re.I)
    if len(paths)!=1:return None
    phrase=re.sub(r'["\'][^"\']+["\']','',query).strip().casefold()
    phrase=re.sub(r'^(?:(?:can|could|would) you |please )','',phrase).strip(' .!?')
    phrase=' '.join(phrase.split())
    forms=(r'make (?:this|the|my) (?:picture|image|photo) (?:darker|a night scene(?: light)?(?: turn down (?:the )?brightness)?)',
           r'(?:darken|dim)(?: (?:this|the|my))?(?: (?:picture|image|photo))?',
           r'(?:lower|turn down) (?:the )?brightness(?: (?:of|on) (?:this|the|my) (?:picture|image|photo))?')
    if not any(re.fullmatch(form,phrase) for form in forms):return None
    return dict(action='darken',input_path=paths[0],brightness=.55)
