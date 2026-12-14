from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from routers import r_catalogos, r_avisos



app = FastAPI()


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# app.include_router(auth.router)
app.include_router(r_catalogos.router)
app.include_router(r_avisos.router)
