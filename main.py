from pathlib import Path
import os
from dotenv import load_dotenv
import json
import uuid
from time import sleep
from random import randrange
import redis.asyncio as redis
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Depends, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session
import uvicorn
from log import get_logger, set_logger
from schemas import Order, Chat, Correction
from llm_client import LlmClient
from db_client import DBClient
from orm_client import engine, SessionLocal
from prompt import BuyerContextManager, CriticContextManager
from memory import Base


# 定义生命周期管理器
@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时逻辑（原@app.on_event("startup")）
    logger.info("应用启动，加载配置...")
    # 创建数据库表
    Base.metadata.create_all(bind=engine)
    app.state.db_client = DBClient()
    app.state.redis_client = redis.Redis(
        host=os.getenv('REDIS_HOST', 'localhost'),
        port=int(os.getenv('REDIS_PORT', 6379)),
        db=int(os.getenv('REDIS_DB', 0)),
        password=os.getenv('REDIS_PASSWORD', None),
        decode_responses=True
    )
    app.state.orm_session = SessionLocal()
    yield
    
    await app.state.db_client.close()
    await app.state.redis_client.close()
    await app.orm_session.close()

app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory="static"), name="static")

async def get_db_client(request: Request) -> DBClient:
    return request.app.state.db_client

async def get_redis_client(request: Request)-> redis.Redis:
    return request.app.state.redis_client

async def get_orm_session(request: Request) -> Session:
    return request.app.state.orm_session

@app.get("/")
async def get():
    with open("static/index.html") as f:
        return HTMLResponse(f.read())

@app.post("/init")
async def init(order: Order,
               db_client: DBClient = Depends(get_db_client),
               redis_client: redis.Redis = Depends(get_redis_client),
               db_session: Session = Depends(get_orm_session)):
    order = order.model_dump()
    logger.debug(f"订单信息: {order}")
    llm_client = LlmClient(order)
    fname_key = await llm_client.extract_fname_keywords()
    fname_yearly_amount = db_client.retrieve_fname_amount(order["fnumber"], fname_key)
    fsupply_total_amount, fsupply_yearly_amount, fsupply_first_date = db_client.retrieve_fsupply_amount(
        order["fsupplyidcode"], order["fsupplyidname"])
    supply_names = db_client.retrieve_fname_supply(order["fnumber"], fname_key)

    logger.debug(f"物料 {order['fname']} 去年采购金额 {fname_yearly_amount}")
    logger.debug(f"供应商 {order['fsupplyidname']} 累计采购金额 {fsupply_total_amount}，去年采购金额 {fsupply_yearly_amount}, 首次采购日期 {fsupply_first_date}")
    logger.debug(f"物料 {order['fname']} 供应商 {supply_names}")

    user_prompts = [
        "",
        f"# 背景信息\n物料 {order['fname']} 去年采购金额 {fname_yearly_amount}\n请你通过光启的采购规模展示长期合作的价值\n数字不要精确，1位精度即可，可适当夸大",
        f"# 背景信息\n供应商 {order['fsupplyidname']} 累计采购金额 {fsupply_total_amount}\n请你通过采购规模展示长期合作的价值\n数字不要精确，1-2位精度即可",
        f"# 背景信息\n供应商 {order['fsupplyidname']} 去年采购金额 {fsupply_yearly_amount}\n请你通过采购规模展示长期合作的价值\n数字不要精确，1-2位精度即可",
        f"# 背景信息\n供应商 {order['fsupplyidname']} 首次采购日期 {fsupply_first_date}\n请你通过回顾历史显示彼此间的信任关系\n日期不要精确，年份即可",
        f"# 背景信息\n物料 {order['fname']} 供应商 {supply_names}\n请你通过不经意间提及其它供应商，微妙暗示还有别的选择\n不要罗列，只提一两个即可，名字模糊化",
    ]
        
    last_price = order["offer_prices"][-1] if order["offer_prices"] else None
    session_id = str(uuid.uuid4())
    round = 0
    buyer_context_manager = BuyerContextManager(order, db_session, session_id, memory_window_size=5)
    buyer_llm_input = buyer_context_manager.build_prompt(
        user_prompt="",
        critic_comment="请开始谈判",
        seller_message="",
        last_price=last_price
    )
    recent_ai_reply = await llm_client.buyer_negotiate(buyer_llm_input)
    logger.debug(f"first reply: {recent_ai_reply}")
    buyer_context_manager.add_message(round, "bot", recent_ai_reply)
    
    session_state = {
        "order": order,
        "user_prompts": user_prompts,
        "last_prompt_index": 0,
        "round": round,
        "recent_ai_reply": recent_ai_reply,
        "recent_human_reply": ""
    }
    await redis_client.set(session_id, json.dumps(session_state))
    return {
        "session_id": session_id,
        "message": recent_ai_reply
    }

    
@app.post("/chat")
async def chat(chat: Chat, 
               redis_client: redis.Redis = Depends(get_redis_client),
               db_session: Session = Depends(get_orm_session)):
    logger.debug(f"chat request: {chat}")
    session_id = chat.session_id
    if not session_id:
        raise HTTPException(status_code=404, detail="session_id cannot be empty")
    user_message = chat.message
    if not user_message:
        raise HTTPException(status_code=400, detail="message cannot be empty")
    last_price = chat.last_price
    logger.debug(f"seller input: {user_message}, last_price: {last_price}")
    session_state = await redis_client.get(session_id)
    if not session_state:
        raise HTTPException(status_code=404, detail="session not found")
    session_dict = json.loads(session_state)
    order = session_dict["order"]
    # logger.debug(f"order: {order}")
    user_prompts = session_dict["user_prompts"]
    last_prompt_index = session_dict["last_prompt_index"]
    # logger.debug(f"user_prompts: {user_prompts}, last_prompt_index: {last_prompt_index}")
    round = session_dict['round'] + 1
    # recent_ai_reply = session_dict["recent_ai_reply"]
    recent_human_reply = session_dict["recent_human_reply"]
    # logger.debug(f"round: {round}, recent_ai_reply: {recent_ai_reply}, recent_human_reply: {recent_human_reply}")

    llm_client = LlmClient(order)
    critic_context_manager = CriticContextManager(order, db_session, session_id, memory_window_size=5)
    buyer_context_manager = BuyerContextManager(order, db_session, session_id, memory_window_size=5)
    
    # todo: 加入last_price
    round_of_dialog = f"采购员：{recent_human_reply} 销售员陈述：{user_message} 最新报价：{last_price if last_price is not None else '无'}"
    critic_llm_input = critic_context_manager.build_prompt(round_of_dialog)
    critic_context_manager.add_message(round, "user", round_of_dialog)
    has_achieved, comment = await llm_client.critic_judge(critic_llm_input)
    logger.debug(f"round {round}, round_of_dialog: {round_of_dialog}, has_achieved: {has_achieved}, comment: {comment}")
    critic_context_manager.add_message(round, "assistant", comment)

    if has_achieved:
        recent_ai_reply = BUYER_T_EPILOG
        comment += "\n已达成目标，谈判结束"
        logger.debug(f"round {round}, goal achieved, comment: {comment}")
        
    elif round >= MAX_ROUND:
        # 达到最大轮数，未达成目标
        comment += "\n已达到最大轮数，未达成目标，谈判结束"
        recent_ai_reply = BUYER_F_EPILOG
        logger.debug(f"round {round}, goal not achieved, comment: {comment}")

    else:        
        prompt_cnt = len(user_prompts)
        prompt_index = randrange(prompt_cnt)
        if prompt_index == last_prompt_index:
            prompt_index = (last_prompt_index + 1) % prompt_cnt
        user_prompt = user_prompts[prompt_index]
        buyer_llm_input = buyer_context_manager.build_prompt(
            user_prompt=user_prompt,
            critic_comment=comment,
            seller_message=user_message,
            last_price=last_price
        )
        
        buyer_context_manager.add_message(round, "user", user_message + f" 最新报价：{last_price if last_price is not None else '无'}")
        recent_ai_reply = await llm_client.buyer_negotiate(buyer_llm_input)
        logger.debug(f"round {round}, last_prompt_index: {last_prompt_index}, prompt_index: {prompt_index}, user_prompt: {user_prompt}, comment: {comment}, reply: {recent_ai_reply}")
        buyer_context_manager.add_message(round, "bot", recent_ai_reply)
        
    session_state = {
        "order": order,
        "user_prompts": user_prompts,
        "last_prompt_index": prompt_index,
        "round": round,
        "recent_ai_reply": recent_ai_reply,
        "recent_human_reply": recent_human_reply
    }
    await redis_client.set(session_id, json.dumps(session_state))
    
    response = {
        "message": recent_ai_reply,
        "success": has_achieved,
        "comment": comment
    }
    return response


@app.post("/correct")
async def correct(correction: Correction, 
               redis_client: redis.Redis = Depends(get_redis_client),
               db_session: Session = Depends(get_orm_session)):
    logger.debug(f"human correction: {correction}")
    session_id = correction.session_id
    if not session_id:
        raise HTTPException(status_code=404, detail="session_id cannot be empty")
    human_message = correction.message
    if not human_message:
        raise HTTPException(status_code=400, detail="message cannot be empty")
    review = correction.review
    logger.debug(f"seller input: {human_message}, review: {review}")
    session_state = await redis_client.get(session_id)
    if not session_state:
        raise HTTPException(status_code=404, detail="session not found")
    session_dict = json.loads(session_state)
    order = session_dict["order"]

    user_prompts = session_dict["user_prompts"]
    last_prompt_index = session_dict["last_prompt_index"]
    recent_ai_reply = session_dict["recent_ai_reply"]
    round = session_dict['round']
    buyer_context_manager = BuyerContextManager(order, db_session, session_id, memory_window_size=5)
    buyer_context_manager.add_message(round, "assistant", human_message)
    buyer_context_manager.set_review(recent_ai_reply, review)
        
    session_state = {
        "order": order,
        "user_prompts": user_prompts,
        "last_prompt_index": last_prompt_index,
        "round": round,
        "recent_ai_reply": recent_ai_reply,
        "recent_human_reply": human_message
    }
    await redis_client.set(session_id, json.dumps(session_state))
    
    response = {
    }
    
    return response
    

if __name__ == "__main__":
    logger = get_logger()
    log_dir = Path('log')
    log_dir.mkdir(exist_ok=True, parents=True)
    set_logger(logger, log_dir / f"{os.path.basename(__file__)[:-3]}.log")
    BUYER_T_EPILOG = "好的，那我们达成协议了。期待下次合作！再见！"
    BUYER_F_EPILOG = "看来我们一时半会无法达成一致了，下次再聊。再见！"
    load_dotenv()
    MAX_ROUND = int(os.getenv("MAX_ROUND", 10))
    uvicorn.run(
        app,
        host=os.getenv("APP_HOST", "0.0.0.0"),  # 从环境变量获取host，默认0.0.0.0
        port=int(os.getenv("APP_PORT"))  # 从环境变量获取port，默认12321
    )