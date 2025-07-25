from datetime import datetime
from sqlalchemy.sql import func
from sqlalchemy import Column, Integer, String, DateTime
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import Session


Base = declarative_base()

class Message(Base):
    __abstract__ = True  # 关键声明，表示这是抽象基类
    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(36))
    round = Column(Integer, nullable=True)  # 对话轮次，从0开始
    role = Column(String(10))  # 'user' or 'assistant' or 'bot'
    content = Column(String)
    review = Column(Integer, nullable=True)  # 1: positive, 0: negative
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
class BuyerMessage(Message):
    __tablename__ = 'buyer_messages'

class CriticMessage(Message):
    __tablename__ = 'critic_messages'

class BufferManager:
    def __init__(self, db_session: Session, session_id: str, window_size: int = 5):
        self.db = db_session
        self.session_id = session_id
        self.window_size = window_size
    
    def add_message(self, round:int, role: str, content: str):
        """添加新消息"""
        message = self.message_class(
            session_id=self.session_id,
            round=round,
            role=role,
            content=content,
            review=None,  # 默认没有评价
        )
        self.db.add(message)
        self.db.commit()
        
    def get_history(self) -> list[dict[str, str]]:
        """获取最近的window_size条对话历史"""
        messages = self.db.query(self.message_class).filter_by(
            session_id=self.session_id
        ).filter(
            self.message_class.role.in_(["user", "assistant"])
        ).order_by(
            self.message_class.created_at.desc()
        ).limit(self.window_size * 2).all()     # window_size的单位是对
        messages = list(reversed(messages))  # 反转顺序，使最新的消息在最后面
        return [{"role": msg.role, "content": msg.content} for msg in messages]
    
    def clear_history(self):
        """清除对话历史"""
        self.db.query(self.message_class).filter_by(
            session_id=self.session_id
        ).delete()
        self.db.commit()
        

class BuyerBufferManager(BufferManager):
    def __init__(self, db_session: Session, session_id: str, window_size: int = 5):
        super().__init__(db_session, session_id, window_size)
        self.message_class = BuyerMessage  # 指定使用的消息类
        
    def set_review(self, content: str, review: int):
        """设置评价"""
        message = self.db.query(self.message_class).filter_by(
            session_id=self.session_id,
            role="bot",
            content=content
        ).first()
        if message:
            message.review = review
            self.db.commit()

class CriticBufferManager(BufferManager):
    def __init__(self, db_session: Session, session_id: str, window_size: int = 5):
        super().__init__(db_session, session_id, window_size)
        self.message_class = CriticMessage  # 指定使用的消息类