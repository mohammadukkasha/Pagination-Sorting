from fastapi import FastAPI, HTTPException, status, Query
from pydantic import BaseModel, EmailStr, field_validator
from datetime import datetime, timezone
from typing import Optional
import string, json, os

USERS_FILE    = "users_db.json"
ANALYSIS_FILE = "analysis_db.json"

def load_json(path, default):
    return json.load(open(path)) if os.path.exists(path) else default

def save_json(path, data):
    json.dump(data, open(path, "w"), indent=2, ensure_ascii=False)

users_db:    dict[str, dict] = load_json(USERS_FILE,    {})
analysis_db: dict[str, list] = load_json(ANALYSIS_FILE, {})


class UserIn(BaseModel):
    name: str
    email: EmailStr
    @field_validator("name")
    @classmethod
    def name_check(cls, v):
        v = v.strip()
        if len(v) < 2: raise ValueError("Name too short!")
        return v

class UserUpdate(BaseModel):
    name:  Optional[str]      = None,
    email: Optional[EmailStr] = None
    @field_validator("name")
    @classmethod
    def name_check(cls, v):
        if v and len(v.strip()) < 2: raise ValueError("Name too short!")
        return v.strip() if v else v

class TextIn(BaseModel):
    text: str
    @field_validator("text")
    @classmethod
    def text_check(cls, v):
        if not v.strip():  raise ValueError("Text can't be empty!")
        if len(v) > 200:   raise ValueError("Max 200 characters!")
        return v


def now(): return datetime.now(timezone.utc).isoformat()

def user_uid():
    nums = [int(k.replace("USR-","")) for k in users_db if k.startswith("USR-")]
    return f"USR-{max(nums, default=0)+1:04d}"

def analysis_uid():
    all_a = [a for v in analysis_db.values() for a in v]
    nums  = [int(a["analysis_id"].replace("ANL-","")) for a in all_a if a["analysis_id"].startswith("ANL-")]
    return f"ANL-{max(nums, default=0)+1:04d}"

def get_user(user_id):
    user = users_db.get(user_id)
    if not user: raise HTTPException(404, f"User '{user_id}' not found.")
    return user

def analyse(text, user_id):
    words = text.split()
    sp    = [c for c in text if c in string.punctuation]
    return {
        "analysis_id": analysis_uid(), "user_id": user_id, "text": text,
        "word_count": len(words),
        "uppercase_letters": sum(c.isupper() for c in text),
        "uppercase_words":   sum(w.isupper() for w in words if w.isalpha()),
        "special_characters": len(sp), "special_chars_used": sorted(set(sp)),
        "analyzed_at": now(),
    }

def validate(limit, offset, sort):
    if limit  <= 0: raise HTTPException(400, "'limit' must be positive.")
    if offset <  0: raise HTTPException(400, "'offset' must be >= 0.")
    if sort not in ("asc","desc"): raise HTTPException(400, "'sort' must be asc or desc.")

def paginate(data, limit, offset): return data[offset: offset+limit]


app = FastAPI(title="User + Text Analysis & Pagination API & Sorting")

@app.get("/")
def root():
    return {"message": "API is running! Visit /docs"}


@app.post("/users", status_code=201, tags=["Users"])
def create_user(data: UserIn):
    if any(u["email"] == data.email.lower() for u in users_db.values()):
        raise HTTPException(409, "Email already exists!")
    user = {"id": user_uid(), "name": data.name.strip(), "email": data.email.lower(), "created_at": now()}
    users_db[user["id"]] = user
    analysis_db[user["id"]] = []
    save_json(USERS_FILE, users_db); save_json(ANALYSIS_FILE, analysis_db)
    return user

@app.get("/users", tags=["Users"])
def all_users(
    limit: int = Query(10),
    offset: int = Query(0),
    sort: str = Query("asc")
):
    try:
        validate(limit, offset, sort)
        data = sorted(users_db.values(), key=lambda u: u["id"], reverse=(sort=="desc"))
        paged = paginate(data, limit, offset)
        return {
            "total": len(users_db),
            "returned": len(paged),
            "limit": limit,
            "offset": offset,
            "sort": sort,
            "users": paged
        }
    except Exception as e:
        return {"error": str(e)}
    

@app.get("/users/{user_id}", tags=["Users"])
def single_user(user_id: str): return get_user(user_id)

@app.put("/users/{user_id}", tags=["Users"])
def update_user(user_id: str, data: UserUpdate):
    user = get_user(user_id)
    if data.name:  user["name"] = data.name
    if data.email:
        if any(u["email"]==data.email.lower() and u["id"]!=user_id for u in users_db.values()):
            raise HTTPException(409, "Email taken!")
        user["email"] = data.email.lower()
    user["updated_at"] = now()
    users_db[user_id]  = user
    save_json(USERS_FILE, users_db)
    return user

@app.delete("/users/{user_id}", tags=["Users"])
def delete_user(user_id: str):
    get_user(user_id)
    name = users_db.pop(user_id)["name"]
    analysis_db.pop(user_id, None)
    save_json(USERS_FILE, users_db); save_json(ANALYSIS_FILE, analysis_db)
    return {"message": f"User '{name}' deleted. "}


@app.post("/users/{user_id}/analyze", tags=["Text Analysis"])
def analyze_text(user_id: str, data: TextIn):
    get_user(user_id)
    result = analyse(data.text, user_id)
    analysis_db[user_id].append(result)
    save_json(ANALYSIS_FILE, analysis_db)
    return result

@app.get("/users/{user_id}/analyze", tags=["Text Analysis"])
def get_analyses(
    user_id: str,
    limit: int = Query(10, description="Number of records to return"),
    offset: int = Query(0, description="Starting index"),
    sort: str = Query("asc", description="Sort order: asc or desc"),
    min_words: Optional[int] = Query(None, description="Minimum word count filter")
):
    
    get_user(user_id)
    validate(limit, offset, sort)

    if min_words is not None and min_words < 0:
        raise HTTPException(status_code=400, detail="'min_words' must be >= 0.")

    data = list(analysis_db.get(user_id, []))

    if min_words is not None:
        data = [a for a in data if a.get("word_count", 0) >= min_words]

    data = sorted(
        data,
        key=lambda a: a.get("analysis_id", 0),
        reverse=(sort == "desc")
    )

    paged = paginate(data, limit, offset)

    return {
        "user_id": user_id,
        "total": len(analysis_db.get(user_id, [])),
        "after_filter": len(data),
        "returned": len(paged),
        "limit": limit,
        "offset": offset,
        "sort": sort,
        "min_words": min_words,
        "analyses": paged
    }