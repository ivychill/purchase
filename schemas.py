from pydantic import BaseModel
from datetime import datetime
from typing import List, Optional

class Order(BaseModel):
    fnumber: str
    fname: str
    fspecification: str
    unit: str
    fqty: int
    fsupplyidcode: str
    fsupplyidname: str
    offer_prices: list[float]
    target_price: float # 目标价格
    force_lower: bool

class Chat(BaseModel):
    session_id: str
    message: str
    last_price: Optional[float] = None  # 上一轮的价格
    
class Correction(BaseModel):
    session_id: str
    review: Optional[int] = None  # 1: positive, 0: negative
    message: str

class SessionState(BaseModel):
    session_id: str 
    order: Optional[Order] = None
    user_prompts: List[str] = []
    last_prompt_index: int = 0
    round: int = 0
    recent_ai_reply: str = ""
    uuid_buyer: str = None
    uuid_critic: str = None
    # history: List[ChatMessage] = []
    # ended: bool = False
    # end_reason: Optional[str] = None