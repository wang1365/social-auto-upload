from fastapi.responses import FileResponse, Response

from sau_core.logos import LogoLibrary
from sau_web import schemas


def register_logo_routes(app, home, lock):
    library = LogoLibrary(home)

    @app.get('/api/v2/logos', response_model=list[schemas.Logo])
    def logos():
        with lock:
            return library.list()

    @app.post('/api/v2/logos', response_model=schemas.Logo, status_code=201)
    def create_logo(body: schemas.LogoInput):
        with lock:
            return library.save(body.model_dump())

    @app.put('/api/v2/logos/{logo_id}', response_model=schemas.Logo)
    def update_logo(logo_id: str, body: schemas.LogoInput):
        with lock:
            library.get(logo_id)
            return library.save(body.model_dump(), logo_id)

    @app.delete('/api/v2/logos/{logo_id}', status_code=204)
    def delete_logo(logo_id: str):
        with lock:
            library.remove(logo_id)
        return Response(status_code=204)

    @app.get('/api/v2/logo-images/{asset_id}')
    def logo_image(asset_id: str):
        return FileResponse(library.path(asset_id), media_type='image/png')
