import os
from pathlib import Path
import pandas as pd
import cx_Oracle
from pymilvus import connections, FieldSchema, CollectionSchema, DataType, Collection, utility
# from sentence_transformers import SentenceTransformer
from log import get_logger, set_logger


logger = get_logger()

class DBClient:
    def __init__(self):
        cx_Oracle.init_oracle_client(
            lib_dir=os.getenv("ORACLE_LIB_DIR")
        )
        self.pool = cx_Oracle.SessionPool(
            user=os.getenv("ORACLE_USER"),
            password=os.getenv("ORACLE_PASSWORD"),
            dsn=cx_Oracle.makedsn(
                os.getenv("ORACLE_HOST"),
                os.getenv("ORACLE_PORT"),
                service_name=os.getenv("ORACLE_SERVICE")
            ),
            min=int(os.getenv("POOL_MIN", 2)),
            max=int(os.getenv("POOL_MAX", 5)),
            increment=int(os.getenv("POOL_INCREMENT", 1)),
            encoding="UTF-8",
            threaded=True,
            timeout=int(os.getenv("POOL_TIMEOUT", 30)),
            wait_timeout=int(os.getenv("POOL_WAIT_TIMEOUT", 300)),
            ping_interval=int(os.getenv("POOL_PING_INTERVAL", 60))
        )

    def close(self):
        if hasattr(self, 'pool') and self.pool:
            self.pool.close()
            self.pool = None
            
    def _execute_query(self, sql):
        """内部方法：从连接池获取连接并执行查询"""
        conn = self.pool.acquire()
        try:
            df = pd.read_sql(sql, conn)
            return df
        except cx_Oracle.DatabaseError as e:
            logger.error(f"数据库查询错误: {e}")
            raise
        finally:
            self.pool.release(conn)  # 确保连接释放回池中

    def retrieve_fname_amount(self, fnumber, fname):
        sql = f"""
            SELECT SUM(FALLAMOUNT) AS YEARLY_AMOUNT
            FROM UF_SYXTDCGDD 
            WHERE (FNUMBER = '{fnumber}' OR FNAME LIKE '%{fname}%') 
            AND TO_DATE(FDATE, 'YYYY-MM-DD')
            BETWEEN TRUNC(SYSDATE, 'YEAR') - INTERVAL '1' YEAR AND TRUNC(SYSDATE, 'YEAR') - INTERVAL '1' DAY
        """
        # logger.debug(sql)
        try:
            df = self._execute_query(sql)
            yearly_amount = df['YEARLY_AMOUNT'].values[0] if not df.empty else 0
            return int(round(yearly_amount, 0))
        except Exception as e:
            logger.error(f"查询失败: {e}")
            return 0

    def retrieve_fsupply_amount(self, fsupplyidcode, fsupplyidname):
        try:
            sql_total = f"""
                SELECT SUM(FALLAMOUNT) AS TOTAL_AMOUNT, MIN(FDATE) AS FIRST_DATE
                FROM UF_SYXTDCGDD 
                WHERE (FSUPPLYIDCODE = '{fsupplyidcode}' OR FSUPPLYIDNAME = '{fsupplyidname}') 
            """
            # logger.debug(sql_total)
            df_total = self._execute_query(sql_total)

            sql_yearly = f"""
                SELECT SUM(FALLAMOUNT) AS YEARLY_AMOUNT
                FROM UF_SYXTDCGDD 
                WHERE (FSUPPLYIDCODE = '{fsupplyidcode}' OR FSUPPLYIDNAME = '{fsupplyidname}') 
                AND TO_DATE(FDATE, 'YYYY-MM-DD')
                BETWEEN TRUNC(SYSDATE, 'YEAR') - INTERVAL '1' YEAR AND TRUNC(SYSDATE, 'YEAR') - INTERVAL '1' DAY
            """
            # logger.debug(sql_yearly)
            df_yearly = self._execute_query(sql_yearly)
            
            total_amount = int(round(df_total['TOTAL_AMOUNT'].values[0], 0)) if not df_total.empty and df_total['TOTAL_AMOUNT'].values[0] else 0
            first_date = df_total['FIRST_DATE'].values[0] if not df_total.empty else None
            yearly_amount = int(round(df_yearly['YEARLY_AMOUNT'].values[0], 0)) if not df_yearly.empty and df_yearly['YEARLY_AMOUNT'].values[0] else 0

            # logger.debug(f"供应商 {fsupplyidname} 累计采购金额 {total_amount}，去年采购金额 {yearly_amount}, 首次采购日期 {first_date}")
            return total_amount, yearly_amount, first_date
    
        except Exception as e:
            logger.error(f"获取供应商数据失败: {str(e)}")
            return 0, 0, None

    def retrieve_fname_supply(self, fnumber, fname):
        try:
            sql = f"""
                SELECT DISTINCT FSUPPLYIDNAME
                FROM UF_SYXTDCGDD 
                WHERE (FNUMBER = '{fnumber}' OR FNAME LIKE '%{fname}%')
                AND FSUPPLYIDNAME NOT LIKE '%光启%' AND FSUPPLYIDNAME NOT LIKE '%尖端%'
            """
            # logger.debug(sql)
            df = self._execute_query(sql)
            supply_names = df['FSUPPLYIDNAME'].tolist() if not df.empty else []
            # logger.debug(f"物料 {fname} 供应商 {supply_names}")
            return supply_names
        
        except Exception as e:
            logger.error(f"获取物料供应商失败: {str(e)}")
            return []


if __name__ == "__main__":
    logger = get_logger()
    log_dir = Path('log')
    log_dir.mkdir(exist_ok=True, parents=True)
    set_logger(logger, log_dir / f"{os.path.basename(__file__)[:-3]}.log")
    
    #显示所有列
    pd.set_option('display.max_columns', None)
    #显示所有行
    pd.set_option('display.max_rows', None)
    #设置value的显示长度为100，默认为50
    pd.set_option('max_colwidth',100)
    
    # fnumber = "3.102.001.0018"
    # fname = "芳纶纸蜂窝"
    # fsupplyidcode = "000672"
    # fsupplyidname = "特一（上海）新材料有限公司"
    fnumber = "4.133.001.0109"
    # fname = "S07-QJSBT胶接工装（左）"
    fname = "胶接工装"
    fsupplyidcode = "000028"
    fsupplyidname = "成都楷航科技有限公司"
    oracle_retriever = DBClient()
    oracle_retriever.retrieve_fname_amount(fnumber, fname)
    oracle_retriever.retrieve_fsupply_amount(fsupplyidcode, fsupplyidname)
    oracle_retriever.retrieve_fname_supply(fnumber, fname)
    oracle_retriever.close()
    logger.info("All data retrieved successfully.")