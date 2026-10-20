from fastapi import HTTPException, Request
from fastapi.routing import APIRoute

from planner.kernel.runtime import http


class UploadRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def limited(request: Request):
            if request.method != "POST":
                return await handler(request)
            declared = request.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > http.MAX_UPLOAD_TOTAL:
                raise HTTPException(413, "Общий размер файлов превышает допустимый.")
            received = 0

            async def receive():
                nonlocal received
                chunk = await request.receive()
                received += len(chunk.get("body", b""))
                if received > http.MAX_UPLOAD_TOTAL:
                    raise HTTPException(413, "Общий размер файлов превышает допустимый.")
                return chunk

            return await handler(Request(request.scope, receive))

        return limited
