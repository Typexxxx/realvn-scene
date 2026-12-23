# Character reference images

REALVN Scene can use a character's picture to describe their appearance and art style for later chat images. The REALVN Scene browser extension collects references on Janitor AI and Chub character pages.

## Set up the extension

1. Disable the old Scene Memory viewer script, if installed. In `brave://extensions` or `chrome://extensions`, turn on **Developer mode** and choose **Load unpacked**.
2. Select the `janitor_extension` folder with `manifest.json`.
3. On Janitor, open backstage **Settings**. Save the bridge key and, for a remote bridge, the Tailscale HTTPS origin. These settings also apply on Chub.

## Collect a character reference

1. Open a character page on Janitor AI or Chub. The extension reads the bot's avatar and character text and sends them to the bridge automatically.
2. On a wide browser window, you can also drop a SillyTavern or Chub character-card PNG onto the small “Drop card PNG” box below the “Scene” toggle. The file must be a PNG under 10 MB. The box reports whether the card was sent.
3. The node describes each picture with its local vision model in the background. This takes about 35–40 seconds per picture and does not delay chat images. The saved description is used first when writing later images for that character.

## Use a manual reference picture

For a picture you choose yourself, put it in:

`<your ComfyUI folder>\user\scene_memory\character_refs\`

Name the file after the character or one of their aliases. Names are matched without regard to uppercase or lowercase. Use `.png`, `.webp`, `.jpg`, or `.jpeg`. The folder is checked when character records load. A manual picture takes priority over an automatically collected one; hand-made characters only accept manual pictures.

## Check that it worked

Open `<your ComfyUI folder>\user\scene_memory\characters.json` and find the character's entry. A saved reference appears in its `reference` block, including the picture description and art style. Text you edit in character memory is not overwritten by reference collection.
