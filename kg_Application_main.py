# Pipeline/query.py
import os
import time
from datetime import datetime
from src.KGApplicationSteps.step1_keyword_matching import KeywordMatchingStep
from src.KGApplicationSteps.step2_path_generation import PathGenerationStep
from src.KGApplicationSteps.step3_path_execution import PathExecutionStep
from src.KGApplicationSteps.step4_summary_generation import SummaryGenerationStep
from config import get_config
from collections import defaultdict  # <--- 🔥 加上这一行
def main():
    """查询流水线主入口"""
    # ！！！用户只需要修改这一行：输入查询问题 ！！！
    # USER_QUERY = "广州市能用于安装光伏的屋顶面积是391.7平方公里。我们选的是JAP72S10-330/SC组件，峰值功率是330W，效率16.4%，光伏板长宽分别是2015mm和996mm。年发电量大概能达到多少？"
    # USER_QUERY = "广州市能用于安装光伏的屋顶面积是391.7平方公里。我们选的是LONGi LR5-72HPH-535M组件，峰值功率是535W，效率20.9%，光伏板长宽分别是2256mm和1133mm。年发电量能达到多少？"
    # USER_QUERY = "上海市总屋顶面积有605平方公里，用的组件效率20%，每平米功率200W。系统寿命20年，折现率8%，效率衰减率每年0.6%，单位运维成本0.05元/W/年，单位初始投资3.21元/W。请计算LCOE。"
    USER_QUERY = "如果在上海开发屋顶光伏，能减少多少碳排放？"
    # USER_QUERY = "苏州市屋顶总面积为506平方千米，假设在苏州开发屋顶光伏，估计年发电量有多大？"
    # USER_QUERY = "假设在苏州开发屋顶光伏，估计经济效益有多大？"
    print("=" * 60)
    print("📋 Knowledge Graph-based retrieval-augmented generation pipeline")
    print("=" * 60)
    
    # 确保输出目录存在
    os.makedirs("output", exist_ok=True)
    # 获取配置
    config = get_config()
    # 初始化上下文365
    context = {
        'user_query': USER_QUERY,
        'config': config,
        'current_step': None,
        'start_node_id': None,
        'computer_path_file': 'output/path_result.json',
        'user_process_file': 'output/process_description.txt',
        'all_matches': [],  # 存储所有匹配节点
        'tried_nodes': set(),  # 记录已经尝试过的节点
        'user_input_cache': {},  # 🔥 新增：跨路径共享的用户输入缓存
        'condition_keywords': [],  # 🔥 新增：条件关键词
        'region_mapper_path':"data/basic/行政区划.xlsx",
        'execution_log': [],
    }

    # 执行步骤
    steps = [
        KeywordMatchingStep(),
        PathGenerationStep(),
        PathExecutionStep(),
        SummaryGenerationStep(),
    ]
    # 第一步：关键词匹配（只执行一次）
    try:
        print("=" * 50)
        print(f"🎯 Executing step: {steps[0].get_step_name()}")
        print("=" * 50)
        steps[0].execute(context)
    except Exception as e:
        print(f"❌ {steps[0].get_step_name()} 失败: {str(e)}")
        print(f"💥 查询中断!")
        return

    # 循环尝试不同的起始节点
    all_matches = context.get('all_matches', [])
    if not all_matches:
        print("❌ 没有找到匹配的起始节点")
        return

    for match in all_matches:
        node_id = match["parameter_id"]
        node_name = match["parameter_name"]
        node_description = match.get("parameter_description", "无描述")
        similarity_score = match.get("similarity_score", 0)

        # 如果已经尝试过这个节点，跳过
        if node_id in context.get('tried_nodes', set()):
            continue

        # 显示节点信息并请求用户确认
        print(f"🔍 目标关键词匹配到节点: {node_name}")
        # print(f"📝 节点描述: {node_description}")
        # print(f"🎯 相似度得分: {similarity_score:.4f}")

        user_confirm = input("❓ Is this the target parameter you wish to query? (yes/no): ").strip().lower()

        if user_confirm not in ['yes', 'y']:
            # print(f"⏭️  跳过节点: {node_name}")
            context['tried_nodes'].add(node_id)
            continue

        # print(f"✅ 确认节点正确，开始执行...")

        # ===== 20260217修改 开始 =====
        context['execution_log'] = []  # 每个节点重新开始记录
        confirmed_node_name = node_name
        confirmed_node_score = similarity_score
        # ===== 20260217修改 结束 =====


        try:
            # 设置当前尝试的节点
            context['start_node_id'] = node_id
            context['tried_nodes'].add(node_id)

            # ========== 步骤2-3：生成所有路径 ==========
            print("=" * 50)
            print(f"🎯 执行步骤: {steps[1].get_step_name()}")
            print("=" * 50)
            steps[1].execute(context)

            # ========== 步骤3：遍历所有路径 ==========
            all_paths = context.get('computer_path_result', {}).get('paths', [])

            if not all_paths:
                raise Exception("该节点没有生成任何路径")

            # ===== 1113修改：执行路径之前，统一收集全部路径的用户输入 =====
            steps[2].collect_all_paths_user_inputs(context, all_paths)

            print(f"\n📊 Node {node_name} has a total of {len(all_paths)} paths; beginning to attempt each one sequentially...")

            # 🔥 记录成功和失败的路径
            successful_paths = []
            failed_paths = []
            skipped_paths = []  # 🔥 新增一个独立列表存跳过的路径
            path_times = {}

            if len(all_paths) > 0:
                # print(f"🔍 找到 {len(all_paths)} 条可能路径，开始尝试...")
                for path_item in all_paths:
                    path_index = path_item.get('path_id') if isinstance(path_item, dict) else path_item
                    path_start_time = time.time()
                    try:
                        context['current_path_index'] = path_index
                        steps[2].execute(context)

                        if 'execution_result' in context:
                            exec_result = context['execution_result']

                            # 👉 1. 检查是否被跳过
                            if exec_result.get('status') == 'skipped':
                                skipped_paths.append(path_index)
                                # 因为下面要 continue，所以这里必须提前记录跳过路径的耗时
                                path_times[path_index] = time.time() - path_start_time
                                continue  # 结束当前路径，直接去跑下一条！

                            # 👉 2. 正常执行的路径
                            path_result = exec_result.get('result')
                            if path_result is not None:
                                successful_paths.append(path_index)
                            else:
                                print(f"  ⚠️ 路径 {path_index} 没有返回计算结果")
                                failed_paths.append(path_index)

                    except Exception as e:
                        path_error = str(e)
                        print(f"❌ 路径 {path_index} 执行失败: {path_error}")
                        failed_paths.append(path_index)

                    # 👉 3. 这就是你提到的那句！
                    # 只要没有被上面的 continue 截断（即成功或报错失败的路径），最后都会走到这里统一记录耗时
                    path_elapsed = time.time() - path_start_time
                    path_times[path_index] = path_elapsed  # ← 完美保留在这里


            # 🔥 所有路径尝试完毕，汇总结果
            print(f"\n{'=' * 60}")
            print(f"📊 节点 {node_name} 所有路径尝试完毕:")
            print(f"   ✅ 成功: {len(successful_paths)} 条路径 {successful_paths}")
            print(f"   ⏭️ 跳过: {len(skipped_paths)} 条路径 {skipped_paths}")
            print(f"   ❌ 失败: {len(failed_paths)} 条路径 {failed_paths}")
            print(f"{'=' * 60}")

            # 🔥 新增：高精度路径优先过滤逻辑
            # 🔥 改进方案：全路径特征扫描
            PRECISION_RULES = {
                # 1. 装机容量：安装面积优于可用面积
                # 'calculate_installed_capacity_from_installable_area': 'calculate_installed_capacity_from_usable_area',

                # 2. 年发电量：安装面积优于可用面积
                # 'calculate_annual_electricity_generation_from_installable_area': 'calculate_annual_electricity_generation_from_usable_area',

                # 3. 组件面积：物理尺寸优于功率效率转换 (新加)
                'calculate_single_pv_module_area_from_dimensions': 'calculate_single_pv_module_area_from_efficiency'
            }

            # 1. 扫描所有成功路径包含的函数集合
            path_to_funcs = defaultdict(set)
            for entry in context.get('execution_log', []):
                if entry['status'] == 'success' and entry['path_index'] in successful_paths:
                    path_to_funcs[entry['path_index']].add(entry['function'])

            # 2. 识别哪些高精度函数被激活了
            active_high_prec_funcs = set()
            for funcs in path_to_funcs.values():
                for f in funcs:
                    if f in PRECISION_RULES:
                        active_high_prec_funcs.add(f)

            # 3. 确定需要屏蔽的低精度函数名单
            blacklisted_low_funcs = {PRECISION_RULES[f] for f in active_high_prec_funcs}

            # 4. 找出包含黑名单函数的路径 ID
            masked_path_ids = set()
            for p_idx, funcs in path_to_funcs.items():
                # 如果这条路径里包含任何一个被“通缉”的低精度函数，拉黑它
                if not funcs.isdisjoint(blacklisted_low_funcs):
                    masked_path_ids.add(p_idx)

            context['masked_path_ids'] = list(masked_path_ids)
            if masked_path_ids:
                print(f"  🎯 检测到高精度路径，已自动精简输出 (屏蔽低精度路径: {list(masked_path_ids)})")

            if successful_paths:
                # 将汇总所需数据写入context
                context['successful_paths'] = successful_paths
                context['failed_paths'] = failed_paths
                context['path_times'] = path_times
                context['confirmed_node_name'] = confirmed_node_name
                context['confirmed_node_score'] = confirmed_node_score
                print("=" * 50)
                print(f"🎯 执行步骤: {steps[3].get_step_name()}")
                print("=" * 50)
                steps[3].execute(context)
                # print(f"✅ {steps[3].get_step_name()} 完成")
            else:
                raise Exception(f"节点 {node_name} 的所有 {len(all_paths)} 条路径均执行失败")
            # 继续下一个节点
            continue

        except Exception as e:
            print(f"❌ 节点 {node_name} 执行失败: {str(e)}")
            print("🔄 尝试下一个节点...")
            continue

    # 所有节点都尝试失败的情况
    print(f"\n{'=' * 60}")

if __name__ == "__main__":
    main()