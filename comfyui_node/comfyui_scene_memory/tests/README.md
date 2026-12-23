# Node test pages

These tests use Node.js and stubs for the page and server. They do not need ComfyUI running and do not render images.
Run the commands from your ComfyUI folder with `node` available on PATH:

```powershell
node ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_writer_render.js
node ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_chat_panel.js
```

`test_writer_render.js` checks the writer page's render submission and model selection behavior, including retries, reloads, lost replies, and HTTP errors. Its fake server queues no ComfyUI work.

`test_chat_panel.js` checks the chat panel's request and status handling, including pending requests across reloads, empty messages, failed status checks, and displaying completed images. Its fake server does not render images.
