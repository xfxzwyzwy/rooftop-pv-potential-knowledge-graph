"""所有Calculator模块共用的基础定义"""

# 全局函数注册表（所有模块共享）
_function_registry = {}

# 全局名称映射表（知识图谱名称 -> 函数名称）
_name_mapping = {}

def register_operator(func):
    """装饰器，自动将函数注册到全局注册表中"""
    _function_registry[func.__name__] = func
    return func
#
# def get_registered_operator(op_name):
#     """根据函数名获取注册的函数"""
#     if op_name in _name_mapping:
#         actual_func_name = _name_mapping[op_name]
#         return _function_registry.get(actual_func_name)
#     return _function_registry.get(op_name)
def get_registered_operator(op_name):
    """根据函数名获取注册的函数"""
    # 先尝试通过名称映射查找
    if op_name in _name_mapping:
        mapped_name = _name_mapping[op_name]
        if mapped_name in _function_registry:
            return _function_registry[mapped_name]

    # 再尝试直接查找
    if op_name in _function_registry:
        return _function_registry[op_name]

    # 如果都找不到，抛出错误
    available_ops = list(_name_mapping.keys()) + list(_function_registry.keys())
    raise ValueError(f"未知的算子: {op_name}。可用算子: {available_ops}")
def get_all_operator_names():
    """返回所有已注册算子的名称列表（知识图谱中的名称）"""
    return list(_name_mapping.keys())

def get_name_mapping():
    """返回名称映射表"""
    return _name_mapping.copy()

def register_name_mapping(knowledge_name, function_name):
    """注册名称映射"""
    _name_mapping[knowledge_name] = function_name