# src/utils/embedding_manager.py
from datetime import time
import time as time_module

import dashscope
import os
from typing import Optional
import requests
from src.utils.api_usage_tracker import usage_value

class EmbeddingManager:
    """向量嵌入管理器"""

    # ===== 1120修改 开始：增加可选统计器和模型名，兼容原有EmbeddingManager(api_key)调用 =====
    def __init__(self, api_key: str, usage_tracker=None, model: str = None):
        """
        初始化嵌入管理器

        Args:
            api_key: DashScope API密钥
        """
        os.environ["DASHSCOPE_API_KEY"] = api_key
        dashscope.api_key = api_key
        self.usage_tracker = usage_tracker
        self.model_name = model or dashscope.TextEmbedding.Models.text_embedding_v3

    def _record_api_usage(self, response, started_at, stage):
        """1120修改：从DashScope响应读取真实usage并登记一次成功的Embedding API调用。"""
        if self.usage_tracker is None:
            return
        usage = getattr(response, "usage", None)
        if usage is None and isinstance(response, dict):
            usage = response.get("usage")
        if usage is None:
            print("⚠️ Embedding API已返回，但响应中没有usage字段，无法准确登记Token和费用。")
            return

        
        # ===== 1120修改：修正Embedding API仅返回total_tokens时的用量统计 =====
        input_tokens = usage_value(usage, "input_tokens", "prompt_tokens")
        output_tokens = usage_value(usage, "output_tokens")
        total_tokens = usage_value(usage, "total_tokens")

        # Embedding API不产生生成Token。
        # 如果接口没有单独返回input_tokens，但返回了total_tokens，
        # 则将total_tokens全部计入输入Token。
        if input_tokens == 0 and total_tokens > 0:
            input_tokens = total_tokens

        if total_tokens == 0:
            total_tokens = input_tokens + output_tokens
        # ===== 1120修改结束 =====

        self.usage_tracker.record(
            stage=stage,
            model=str(self.model_name),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            elapsed_seconds=time_module.perf_counter() - started_at
        )

    # ===== 1120修改 结束 =====

    def generate_embedding(self, text: str) -> Optional[list]:
        """
        生成文本的嵌入向量

        Args:
            text: 输入文本

        Returns:
            向量列表，失败返回None
        """
        if not text or not text.strip():
            print("警告: 文本为空，无法生成embedding")
            return None

        try:
            # ===== 1120修改 开始：记录单条Embedding API调用Token与耗时 =====
            api_started = time_module.perf_counter()
            resp = dashscope.TextEmbedding.call(
                model=self.model_name,
                input=text,
                dimension=1024,
                output_type="dense"
            )

            if resp.status_code == 200:
                self._record_api_usage(resp, api_started, "step1_embedding")
                return resp.output["embeddings"][0]["embedding"]
            else:
                print(f"Embedding生成失败: {resp.message}")
                return None

        except Exception as e:
            print(f"生成嵌入时出错: {e}")
            return None

    def generate_batch_embedding(self, texts: list) -> Optional[list]:
        """
        批量生成文本的嵌入向量

        Args:
            texts: 输入文本列表

        Returns:
            向量列表，失败返回None
        """
        if not texts:
            return None

        # 过滤空文本
        valid_texts = [text for text in texts if text and text.strip()]
        if not valid_texts:
            print("警告: 所有文本都为空，无法生成embedding")
            return None

        try:
            # ===== 1120修改 开始：记录批量Embedding API调用Token与耗时 =====
            api_started = time_module.perf_counter()
            resp = dashscope.TextEmbedding.call(
                model=self.model_name,
                input=valid_texts,
                dimension=1024,
                output_type="dense"
            )

            if resp.status_code == 200:
                self._record_api_usage(resp, api_started, "step1_embedding_batch")
                # 返回所有embedding
                return [item["embedding"] for item in resp.output["embeddings"]]
            else:
                print(f"批量Embedding生成失败: {resp.message}")
                return None

        except Exception as e:
            print(f"批量生成嵌入时出错: {e}")
            return None

    import requests
    import time

    def generate_batch_embedding_with_retry(self, texts: list, max_retries: int = 3) -> Optional[list]:
        """
        批量生成embedding，带重试和超时机制
        """
        if not texts:
            return None

        valid_texts = [text for text in texts if text and text.strip()]
        if not valid_texts:
            print("警告: 所有文本都为空，无法生成embedding")
            return None

        for retry in range(max_retries):
            try:
                # 设置超时（连接超时5秒，读取超时30秒）
                # ===== 1120修改 开始：记录带重试机制的批量Embedding API调用 =====
                api_started = time_module.perf_counter()
                resp = dashscope.TextEmbedding.call(
                    model=self.model_name,
                    input=valid_texts,
                    dimension=1024,
                    output_type="dense",
                    # 添加超时参数
                    timeout=(5, 30)
                )

                if resp.status_code == 200:
                    self._record_api_usage(resp, api_started, "step1_embedding_batch_retry")
                    return [item["embedding"] for item in resp.output["embeddings"]]
                else:
                    print(f"批量Embedding生成失败 (尝试 {retry + 1}/{max_retries}): {resp.message}")

            except requests.exceptions.Timeout:
                print(f"API请求超时 (尝试 {retry + 1}/{max_retries})")
            except Exception as e:
                print(f"批量生成嵌入时出错 (尝试 {retry + 1}/{max_retries}): {e}")

            if retry < max_retries - 1:
                wait_time = 2 ** retry
                print(f"        等待{wait_time}秒后重试...")
                time.sleep(wait_time)

        print(f"        ✗ 当前批次embedding生成失败，已重试{max_retries}次")
        return None

    def is_chinese(self, text: str) -> bool:
        """
        判断文本是否主要为中文

        Args:
            text: 待判断文本

        Returns:
            True if 主要为中文, False if 主要为英文/其他
        """
        if not text:
            return False

        chinese_chars = 0
        total_chars = 0

        for char in text:
            if '\u4e00' <= char <= '\u9fff':  # 中文字符范围
                chinese_chars += 1
            if char.strip():  # 非空白字符
                total_chars += 1

        if total_chars == 0:
            return False

        # 如果中文字符占比超过30%，认为是中文
        return (chinese_chars / total_chars) > 0.3

    def translate_text(self, text: str, target_lang: str = 'en') -> Optional[str]:
        """
        翻译文本（使用DashScope的通义千问LLM）

        Args:
            text: 待翻译文本
            target_lang: 目标语言 ('en' 或 'zh')

        Returns:
            翻译后的文本，失败返回None
        """
        if not text or not text.strip():
            print("警告: 文本为空，无法翻译")
            return None

        try:
            # 构建翻译提示词
            if target_lang == 'en':
                prompt = f"请将以下中文翻译成英文，只返回翻译结果，不要有任何额外说明：\n{text}"
            else:
                prompt = f"请将以下英文翻译成中文，只返回翻译结果，不要有任何额外说明：\n{text}"

            # 调用DashScope Generation API（通义千问）
            from dashscope import Generation

            resp = Generation.call(
                model='qwen-turbo',  # 使用快速模型
                prompt=prompt,
                max_tokens=100,
                temperature=0.1  # 低温度保证翻译稳定性
            )

            if resp.status_code == 200:
                translated = resp.output.text.strip()
                # 清理可能的引号或多余内容
                translated = translated.strip('"\'""''「」『』')
                return translated
            else:
                print(f"翻译失败: {resp.message}")
                return None

        except Exception as e:
            print(f"翻译时出错: {e}")
            return None
