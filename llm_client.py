import os
import json
from typing import List, Dict
import uuid
import asyncio
from pathlib import Path
from openai import OpenAI
from log import get_logger, set_logger


logger = get_logger()

class LlmClient:
    def __init__(self, order):
        self.client = OpenAI(
            api_key=os.getenv("OPENAI_API_KEY"),  # 从环境变量读取API密钥
            base_url=os.getenv("OPENAI_BASE_URL")  # 从环境变量读取Base URL
        )
        self.order = order
    
    def inputs(self):
        return {
            "fnumber": self.order["fnumber"],
            "fname": self.order["fname"],
            "fspecification": self.order["fspecification"],
            "unit": self.order["unit"],
            "fqty": self.order["fqty"],
            "fsupplyidcode": self.order["fsupplyidcode"],
            "fsupplyidname": self.order["fsupplyidname"],
            "offer_price": str(self.order["offer_price"]),
            "target_price": str(self.order["target_price"]),
            "accept_price": str(self.order["accept_price"]),
            "contact": self.order["contact"]
        }

    # model: 以qwen-vl-plus为例，可按需更换模型名称。模型列表：https://help.aliyun.com/zh/model-studio/getting-started/models
    async def _request(self, content: str, model: str="deepseek-v3"):
        loop = asyncio.get_event_loop()

        response = await loop.run_in_executor(
            None,  # 使用默认线程池
            lambda: self.client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": content}]
            )
        )
        
        return response.choices[0].message.content if response.choices else None
    
    
    async def _request_with_memory(self, messages: List[Dict], model: str="deepseek-v3"):
        # logger.debug(f"messages: {messages}")
        loop = asyncio.get_event_loop()

        response = await loop.run_in_executor(
            None,  # 使用默认线程池
            lambda: self.client.chat.completions.create(
                model=model,
                messages=messages
            )
        )
        
        return response.choices[0].message.content if response.choices else None
    
    async def extract_fname_keywords(self):
        # 定义一个字符串，用于描述任务要求
        content = f"任务：提取关键字眼。要求：仅输出关键字眼，不作任何解释。例如：输入：RH-JYYJ前缘梁（右）成型工装, 输出：前缘梁成型工装；输入：{self.order["fname"]}，输出："
        # content = [
        #                 {"type": "text",
        #                 "text": f"提取关键字眼。例如：输入：RH-JYYJ前缘梁（右）成型工装, 输出：前缘梁成型工装；输入：{self.order["fname"]}，输出："}
        #             ]
        # 调用_request方法，传入content和模型deepseek-v3，获取关键字
        keywords = await self._request(content, model="deepseek-v3")
        # 打印日志，记录物料名称和提取的关键字
        logger.debug(f"物料名称：{self.order["fname"]}， 提取关键字: {keywords}")
        # 返回关键字
        return keywords
    
    async def _extract_json(self, content: str):
        content = f"提取json，去掉前后多余的字符。例如：输入：```json\n{{\n    \"has_achieved\": 0,\n    \"comment\": \"OK\"\n}}\n```, 输出：{{\"has_achieved\": 0, \"comment\": \"OK\"}}；输入：{content}，输出："
        json_str = await self._request(content, model="deepseek-v3")
        logger.debug(f"json_str: {json_str}")
        return json_str
    
    async def buyer_negotiate(self, content: List[Dict]):
        """买方进行谈判"""
        return await self._request_with_memory(content, model="deepseek-v3")
                
    # - has_achieved: 0或1。0表示未达成目标，继续谈判；1表示达成目标，谈判结束。
    # - comment: 你的简短评论。
    async def critic_judge(self, content: List[Dict]):
        json_str = await self._request_with_memory(content, model="deepseek-v3")
        logger.debug(f"json_str: {json_str}")
        if json_str:
            try:
                json_data = json.loads(json_str)
                return json_data.get("has_achieved", 0), json_data.get("comment", "")
            except json.JSONDecodeError:
                logger.error("Failed to decode JSON response, attempting to extract JSON string")
                json_str = await self._extract_json(json_str)
                json_data = json.loads(json_str)
                return json_data.get("has_achieved", 0), json_data.get("comment", "")
        # 如果请求结果为空，返回错误信息
        return 0, "No response received"
        
    # # 序列化为字典以便存储
    # def to_dict(self):
    #     return {
    #         # "uuid": self.uuid,
    #         # "user": self.user,
    #         "order": self.order,
    #         }

    # # 从字典恢复对象
    # @classmethod
    # def from_dict(cls, data: dict):
    #     llm_client = cls(data["order"])
    #     # llm_client = cls(data["user"], data["order"])
    #     # bot.uuid = data.get("uuid", str(uuid.uuid4()))
    #     return llm_client
        

async def main():    
    # order = {
    #     "fnumber": "3.102.001.0018",
    #     "fname": "芳纶纸蜂窝",
    #     "fspecification": "型号：ACT3-3.2-48，1300（L）*2560（W）*60mm（T）",  # truncate_string处理后结果
    #     "unit": "片",
    #     "fqty": "14",
    #     "fsupplyidcode": "000672",
    #     "fsupplyidname": "特一（上海）新材料有限公司",
    #     "offer_price": 7200,
    #     "target_price": 6600,
    #     "accept_price": 6900，
    #     "contact": "王经理"
    # },

    order = {
        "fnumber": "4.133.001.0109",
        "fname": "S07-QJSBT胶接工装（左）",
        "fspecification": "KJ577-V2-1395，尺寸：1180*1140*740mm，类型：立式，材质：Q235钢，单位公斤：660kg，单位立方：0.087m³，非共模工装",
        "unit": "套",
        "fqty": "1",
        "fsupplyidcode": "000028",
        "fsupplyidname": "成都楷航科技有限公司",
        "offer_price": 30000,
        "target_price": 25000,
        "accept_price": 28000,
        "contact": "许经理"
    }


if __name__ == "__main__":
    logger = get_logger()
    log_dir = Path('log')
    log_dir.mkdir(exist_ok=True, parents=True)
    set_logger(logger, log_dir / f"{os.path.basename(__file__)[:-3]}.log")
    
    llm_client = LlmClient()
    llm_client.request("S07-QJSBT胶接工装（左）")
