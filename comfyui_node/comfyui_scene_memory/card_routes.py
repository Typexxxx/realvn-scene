"""Writer endpoints for the card pilot, evidence and human review."""
import asyncio
from pathlib import Path
import re

from aiohttp import web

from .card_pipeline import CardPipeline
from .model_cards import EDITABLE, FAMILIES, TYPES


def register_card_routes(server):
    state = None
    routes = server.routes

    def pipeline():
        nonlocal state
        if state is None:
            state = CardPipeline(server)
        return state

    async def card_or_404(request):
        raw = request.match_info["identity"]
        if not re.fullmatch(r"[1-9][0-9]{0,10}",raw):
            raise web.HTTPNotFound()
        card = await asyncio.to_thread(pipeline().cards.get,int(raw))
        if card is None:
            raise web.HTTPNotFound()
        return card

    @routes.get("/scene-memory/writer/cards")
    async def page(request):
        return web.FileResponse(Path(__file__).with_name("model_cards.html"))

    @routes.get("/scene-memory/writer/cards/api")
    async def overview(request):
        current = pipeline()
        cards = await asyncio.to_thread(current.cards.cards)
        if any(item["status"]=="queued" for item in cards):
            current.start()
        return web.json_response({"cards":cards,"types":TYPES,"style_families":FAMILIES,"editable":EDITABLE})

    @routes.post("/scene-memory/writer/cards/api/pilot")
    async def pilot(request):
        current = pipeline()
        async with current.admission:
            try:
                cards = await asyncio.to_thread(current.enqueue)
            except (OSError,ValueError,StopIteration) as exc:
                raise web.HTTPBadRequest(text=str(exc)) from exc
        current.start()
        return web.json_response({"cards":cards},status=202)

    @routes.post("/scene-memory/writer/cards/api/{identity}/retry")
    async def retry(request):
        card = await card_or_404(request)
        if card["status"] != "partial" and not (card["status"] == "review" and card.get("sources",{}).get("incomplete")):
            raise web.HTTPConflict(text="Only incomplete cards need a retry.")
        current = pipeline()
        await asyncio.to_thread(current.cards.update,card["id"],{"error":None},"queued")
        current.start()
        return web.json_response({"queued":True})

    @routes.post("/scene-memory/writer/cards/api/{identity}/review")
    async def review(request):
        card = await card_or_404(request)
        body = await request.json()
        if not isinstance(body,dict):
            raise web.HTTPBadRequest(text="Enter card edits.")
        try:
            revised = await asyncio.to_thread(pipeline().cards.review,card["id"],body.get("revision"),body.get("fields"))
        except ValueError as exc:
            raise web.HTTPConflict(text=str(exc)) from exc
        return web.json_response(revised)

    @routes.get("/scene-memory/writer/cards/api/{identity}/evidence/{area}/{filename}")
    async def evidence(request):
        card = await card_or_404(request)
        area,name = request.match_info["area"],request.match_info["filename"]
        folders = {"previews":r"[0-9]{2}\.jpg","ab":r"[0-9]{2}-[ab]\.png"}
        if area=="card" and name in ("description.md","card.json","page.txt","log.txt"):
            path = pipeline().cards.folder(card["id"])/name
            return web.FileResponse(path,headers={"Content-Type":"text/plain; charset=utf-8",
                                                   "X-Content-Type-Options":"nosniff"})
        if area not in folders or not re.fullmatch(folders[area],name):
            raise web.HTTPNotFound()
        path = pipeline().cards.folder(card["id"])/area/name
        if not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path)

