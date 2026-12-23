# REALVN Scene chat theme for SillyTavern

Centred 800 px chat column, round avatars beside rounded bubbles, dark palette, swipe arrows at the bubble sides.
The palette is the `--smt-*` variables at the top of `janitor-style.css`. `#chat` stays see-through so the scene add-on's picture shows behind the messages.

## Import
1. In SillyTavern open User Settings (the person-and-gear icon).
2. Under UI Theme, click the import button (arrow-up icon) next to the theme list.
3. Pick `scene-memory-janitor.json` from this folder, then choose "REALVN Scene Chat" in the theme list.
4. Important: SillyTavern's import saves the theme but does not apply it, even though the list already shows its name. Pick any other theme in the list, then pick "REALVN Scene Chat" again. That applies it (the "Custom CSS" box then fills in).

If you edit `janitor-style.css`, paste it into the "Custom CSS" box in the same panel, or regenerate the preset's `custom_css` (the test `test_st_theme.py` checks both match).
