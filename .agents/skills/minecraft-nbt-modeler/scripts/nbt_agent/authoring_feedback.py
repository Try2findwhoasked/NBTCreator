"""Attach actionable scope to authoring protocol errors without exposing credentials."""
from nbt_agent.protocol import fingerprint


RECOVERY = {
    'WRITE_OUT_OF_SCOPE': ('component', '核对本包写盒、可写选区和局部原点。逐格补丁使用全局 XYZ。'),
    'PROTECTED_POSITION': ('component', '让上级核对该保护坐标与安装方式。'),
    'PATCH_BASE_MISMATCH': ('component', '重读对应页，核对坐标、旧方块和墙层。'),
    'READ_PAGE_REQUIRED': ('component', '读取列出的必要页，并随补丁回传各页回执。'),
    'READ_PAGE_INVALID': ('component', '使用当前包、修订及租约重新读取对应页。'),
    'TRIAL_CHANGED': ('component', '重新试摆需要提交的操作，核对试摆哈希。'),
    'CONTACT_CHECK_FAILED': ('component', '按回执坐标核对半砖朝向、承托或接缝。'),
    'PLACEMENT_TRIAL_CHANGED': ('component', '用当前租约、读页和同一摆放计划重新试摆。'),
    'KNOWLEDGE_CHECK_FAILED': ('component', '根据差异格点修正试摆。要求与实际范围冲突时联系区域负责人。'),
    'KNOWLEDGE_SOURCE_CHANGED': ('lead', '核对参考集合、资料启用状态和原文哈希，必要时使用当前来源重新签发。'),
    'WRITE_SCOPE_OVERLAP': ('region', '重新划分两个工作包的写区或向上级申报共享接口。'),
    'READ_DEPENDENCY_CHANGED': ('region', '核对被改动的支点，调整划分后重新签发。'),
    'DETAIL_CHECK_FAILED': ('region', '按构件回执定位缺块、托件接面或遮挡位置，再复验候选。'),
    'DETAIL_ACCESS_FAILED': ('lead', '查看当前制作源起点和被阻断的操作站位，核对跨区通行。'),
    'DETAIL_ACCESS_START_REQUIRED': ('lead', '在制作源坐标上下文声明实际入口起点。'),
    'STAIR_UPDATE_DRIFT': ('region', '核对同层楼梯的朝向及交接，在同一候选中复验所需邻块。'),
    'DETAIL_UNANCHORED': ('region', '沿接面回查承托层，复核断点处的坐标和负责工作包。'),
    'FIXTURE_SUPPORT_LOST': ('region', '沿灯链、窗框或靠背的原接面回查承托。若坐标超出读区，由上级复核合模路径。'),
    'DETAIL_BEARING_UNVERIFIED': ('region', '核对接触位置的实际方块形状，补齐可验证的承托。'),
    'PATCH_OVERLAP': ('region', '由上级分配重叠坐标后重新签发。'),
    'STALE_PARENT': ('lead', '从当前制作版新建运行并重新签发需要的范围。'),
    'ROUTE_FAILED': ('lead', '查看目标脚位与静态路线报告，重新安排冲突候选。'),
    'ROUTE_LEG_FAILED': ('lead', '查看失败的声明路线段与受影响位置。'),
    'EVIDENCE_INVALID': ('lead', '核对原源、机位和图像哈希，补做对应复验。'),
    'RENDER_CONFIG_MISMATCH': ('lead', '使用同一固定机位和预构建纹理配置重新出图。'),
}


def annotate(method, params, code, details):
    audience, next_check = RECOVERY.get(code, ('caller', '按回执中的校验结果检查本次输入。'))
    package = params.get('package_id') or params.get('parent_id')
    issue = fingerprint('authoring_issue', [method, package, code, details])[:24]
    return dict(details, feedback=dict(issue_id=issue, code=code, stage=method.split('.', 1)[1],
                                       audience=audience, package_id=package, next_check=next_check))
