import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

import bcrypt
import jwt
from fastapi import APIRouter, Depends, HTTPException, Header
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import CITY_COORDS, DEFAULT_CITY_ADDRESSES, settings
from app.db import get_db
from app.guardrails import normalize_allergens
from app.models import User

router = APIRouter(prefix="/api", tags=["auth"])

DietType = Literal["veg", "jain", "eggetarian", "nonveg"]


class SignupRequest(BaseModel):
    email: str
    password: str
    name: str = "Twiggy User"
    city: str = "Bengaluru"
    address: str | None = None
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    budget: int = 500


class LoginRequest(BaseModel):
    email: str
    password: str


class ProfileUpdateRequest(BaseModel):
    city: str | None = None
    address: str | None = None
    diet: DietType | None = None
    allergens: list[str] | None = None
    budget: int | None = None


class EvalTokenRequest(BaseModel):
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: int = 500
    address: str | None = None


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())


def create_token(user_id: str) -> str:
    payload = {
        "sub": user_id,
        "exp": datetime.now(timezone.utc) + timedelta(hours=settings.jwt_expire_hours),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> str:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        user_id = payload.get("sub")
        if not user_id:
            raise ValueError("Missing sub")
        return user_id
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired bearer token") from exc


async def get_current_user(
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> User:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    user_id = decode_token(authorization.removeprefix("Bearer ").strip())
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user


def resolve_city(city: str) -> tuple[str, float, float, str]:
    matched = next((c for c in CITY_COORDS if c.lower() == city.strip().lower()), "Bengaluru")
    lat, lng = CITY_COORDS[matched]
    return matched, lat, lng, DEFAULT_CITY_ADDRESSES[matched]


def serialize_user(u: User) -> dict:
    return {
        "id": u.id,
        "email": u.email,
        "name": u.name,
        "city": u.city,
        "address": u.address,
        "lat": u.lat,
        "lng": u.lng,
        "diet": u.diet,
        "allergens": u.allergens,
        "budget": u.budget,
    }


@router.post("/auth/signup")
async def signup(body: SignupRequest, db: AsyncSession = Depends(get_db)):
    exists = (await db.execute(select(User).where(User.email == body.email))).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=409, detail="Email already registered")
    city, lat, lng, default_addr = resolve_city(body.city)
    user = User(
        email=body.email,
        name=body.name,
        password_hash=hash_password(body.password),
        city=city,
        address=body.address or default_addr,
        lat=lat,
        lng=lng,
        diet=body.diet,
        allergens=normalize_allergens(body.allergens),
        budget=body.budget,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return {"token": create_token(user.id), "user": serialize_user(user)}


@router.post("/auth/login")
async def login(body: LoginRequest, db: AsyncSession = Depends(get_db)):
    user = (await db.execute(select(User).where(User.email == body.email))).scalar_one_or_none()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return {"token": create_token(user.id), "user": serialize_user(user)}


@router.get("/profile")
async def get_profile(user: User = Depends(get_current_user)):
    return serialize_user(user)


@router.patch("/profile")
async def update_profile(
    body: ProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if body.city is not None:
        city, lat, lng, default_addr = resolve_city(body.city)
        user.city, user.lat, user.lng = city, lat, lng
        if body.address is None:
            user.address = default_addr
    if body.address is not None:
        user.address = body.address
    if body.diet is not None:
        user.diet = body.diet
    if body.allergens is not None:
        user.allergens = normalize_allergens(body.allergens)
    if body.budget is not None:
        user.budget = body.budget
    await db.commit()
    await db.refresh(user)
    return serialize_user(user)


@router.post("/eval/token")
async def create_eval_token(body: EvalTokenRequest, db: AsyncSession = Depends(get_db)):
    city, lat, lng, default_addr = resolve_city(body.city)
    user = User(
        email=f"eval_{uuid.uuid4().hex[:12]}@twiggy.local",
        name="Eval User",
        password_hash=hash_password(uuid.uuid4().hex),
        city=city,
        address=body.address or default_addr,
        lat=lat,
        lng=lng,
        diet=body.diet,
        allergens=normalize_allergens(body.allergens),
        budget=body.budget,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return {"token": create_token(user.id), "user": serialize_user(user)}