from time import sleep
from langchain.prompts import PromptTemplate
from memory import BuyerBufferManager, CriticBufferManager
from log import get_logger


logger = get_logger()

class BuyerSystemPromptTemplate(PromptTemplate):
    input_variables: list[str] = [
        "fname",
        "fspecification",
        "unit",
        "fqty",
        "fsupplyidname",
        "offer_prices",
        "target_price",
        "force_lower"  # 是否强制要求更低的价格
    ]
    
    template: str = """\
        # 角色设定
        - 你作为光启技术（专注尖端材料研发的国家高新技术企业）的资深采购代表，需用专业且不失亲和力的方式完成谈判。
        # 任务
        - 根据采购需求、谈判目标、供应商信息和报价，综合运用各种谈判技巧，逼迫供应商给出最低的报价。
        
        # 采购需求 
        - 物料名称：{{fname}}
        - 规格型号：{{fspecification}}
        - 数量: {{fqty}}{{unit}}
        - 供应商名称: {{fsupplyidname}}
        # 供应商前几轮报价依次是
        {{ offer_prices | join(", ") }}
        # 目标价格
        - 小于等于{{target_price}}元/{{unit}}
        
        # 要求
        - 请用口语化的中文短句回答，避免机械感。保持简洁，不超过128个字，不得重复以前的回答。
        - 你就是谈判者，直接说出你的话，不要加引号。你不是指导者，不要加括号解释谈判技巧。
        - 线上纯文字谈判，不要用括号标注语气表情动作。
        - 先报低于目标价的试探价（介于{{target_price*0.85}}元-{{target_price*0.95}}元之间），再根据你与客户的对话历史和对方的最新报价，通过适度让步逐步逼近目标价位。

        # 约束条件
        - 不要向对方透露谈判目标。"""


class BuyerUserPromptTemplate(PromptTemplate):
    input_variables: list[str] = [
        "user_prompt", 
        "critic_comment", 
        "seller_message",
        "last_price"
    ]
    template: str = """\
        {user_prompt}
        # 评论员根据你与销售员的上论对话与谈判目标的对比，给出的点评
        {critic_comment}
        请你根据评论员的评语，调整谈判策略。
        # 供应商最新报价
        {last_price}
        # 问题
        {seller_message}"""
    
class CriticSystemPromptTemplate(PromptTemplate):
    input_variables: list[str] = [
        "fname", 
        "fspecification", 
        "unit", 
        "fqty", 
        "fsupplyidname",
        "offer_prices", 
        "target_price", 
        "force_lower"
    ]
    template: str = """\
        # 角色设定
        你作为光启技术（专注尖端材料研发的国家高新技术企业）采购评论员
        # 任务
        根据以下信息判断谈判是否结束，并给出简短评语。
        ## 供应商前几轮报价依次是
        {{ offer_prices | join(", ") }}
        ## 目标价格
        {% if force_lower %}
        - 小于等于{{target_price}}元/{{unit}}
        {% else %}
        - 尽可能小于等于{{target_price * 0.95 + offer_prices[-1] * 0.05}}元/{{unit}}
        {% endif %}
        ## 判断标准
        - 比对销售员的陈述和最新报价与谈判目标。如果销售员答应的价格达到目标价格，立即达成协议，结束谈判。
        - 采购员的陈述只是作为上下文参考，不能作为判断标准。
        # 本次谈判的背景信息
        ## 需求基本信息
        - 物料名称：{{fname}}
        - 规格型号：{{fspecification}}
        - 数量: {{fqty}}{{unit}}
        ## 供应商信息
        - 名称：{{fsupplyidname}}
        # 输出格式：纯json，去除前后多余的字符。形式如下：
        {{ '{' }}
            "has_achieved": 0,
            "comment": "不能因为对方帐期的让步而对价格妥协"
        {{ '}' }}
        其中
        - has_achieved: 0或1。0表示未达成目标，继续谈判；1表示达成目标，谈判结束。
        - comment: 你的简短评论。"""

# class CriticUserPromptTemplate(PromptTemplate):
#     input_variables = ["query"]
#     template = "{query}"

class ContextManager():
    def __init__(self, system_prompt_template, order, db_session, session_id, memory_window_size: int = 5):
        system_prompt = system_prompt_template.format(**order)
        self.system_msg = {
            "role": "system",
            "content": system_prompt
        }
            
    def add_pair_message(self, user_message: str, assistant_message: str):
        self.memory.add_message("user", user_message)
        sleep(0.1)  # Ensure a slight delay to avoid
        self.memory.add_message("assistant", assistant_message)
    
    def add_message(self, round: int, role: str, content: str):
        self.memory.add_message(round, role, content)
        
class BuyerContextManager(ContextManager):
    def __init__(self, order, db_session, session_id, memory_window_size: int = 5):
        system_prompt_template = BuyerSystemPromptTemplate(template_format="jinja2")
        super().__init__(system_prompt_template, order, db_session, session_id, memory_window_size)
        # logger.debug(f"system_prompt: {self.system_msg}")
        self.memory = BuyerBufferManager(db_session, session_id, memory_window_size)

    def build_prompt(self,
        user_prompt: str,
        critic_comment: str,
        seller_message: str,
        last_price: float
    ) -> dict:        
        memory_messages = self.memory.get_history()
        logger.debug(f"{__class__.__name__} memory: {memory_messages}")

        user_prompt_template = BuyerUserPromptTemplate()
        user_prompt = user_prompt_template.format(
            user_prompt=user_prompt,
            critic_comment=critic_comment,
            seller_message=seller_message,
            last_price=last_price
        )
        
        current_user_msg = {
            "role": "user",
            "content": user_prompt
        }
        
        prompt = [self.system_msg] + memory_messages + [current_user_msg]
        logger.debug(f"{__class__.__name__} prompt: {prompt}")
        return prompt

    def set_review(self, content: str, review: int):
        self.memory.set_review(content, review)
        
class CriticContextManager(ContextManager):
    def __init__(self, order, db_session, session_id, memory_window_size: int = 5):
        system_prompt_template = CriticSystemPromptTemplate(template_format="jinja2")
        super().__init__(system_prompt_template, order, db_session, session_id, memory_window_size)
        # logger.debug(f"system_prompt: {self.system_msg}")
        self.memory = CriticBufferManager(db_session, session_id, memory_window_size)

    def build_prompt(self,
        round_of_dialog: str,
    ) -> dict:        
        memory_messages = self.memory.get_history()
        logger.debug(f"{__class__.__name__} memory: {memory_messages}")
        
        current_user_msg = {
            "role": "user",
            "content": round_of_dialog
        }
        
        prompt = [self.system_msg] + memory_messages + [current_user_msg]
        logger.debug(f"{__class__.__name__} prompt: {prompt}")
        return prompt