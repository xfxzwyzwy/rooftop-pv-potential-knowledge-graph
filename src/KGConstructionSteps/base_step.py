# src/steps/base_step.py
"""
步骤抽象基类，定义所有步骤的统一接口
"""

from abc import ABC, abstractmethod
from typing import Dict, Any


class PipelineStep(ABC):
    """流水线步骤抽象基类"""

    @abstractmethod
    def execute(self, context: Dict[str, Any], config: Dict[str, Any]) -> None:
        """
        执行步骤
        Args:
            context: 流水线上下文，用于在步骤间传递数据
            config: 全局配置信息
        """
        pass

    def get_step_name(self) -> str:
        """获取步骤名称"""
        return self.__class__.__name__