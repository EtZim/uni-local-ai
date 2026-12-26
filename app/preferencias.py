"""Preferências de comportamento escolhidas pelo usuário; sem padrão implícito."""

BASE_INSTRUCTION_KEY = "behavior/base_instruction"


def base_instruction(settings):
    return settings.value(BASE_INSTRUCTION_KEY, "", type=str).strip()


def save_base_instruction(settings, text):
    text = text.strip()
    if text:
        settings.setValue(BASE_INSTRUCTION_KEY, text)
    else:
        settings.remove(BASE_INSTRUCTION_KEY)
    settings.sync()
