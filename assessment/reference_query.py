"""Conservative aliases for reference retrieval, never for assessment facts."""
import re

_CRACK_ACTIVITY = re.compile(r'(?:还在活动|是否活动|有没有活动|活动性|是否还在张开|还在张开)')
_WET_SURFACE = re.compile(r'湿斑|潮湿|湿印|水印')
_NO_FLOW = re.compile(r'(?:未见|没有|没见到|没见|没|不见|看不到|无)(?:明显)?(?:流水|水流|滴水|流淌)')
_FORMAL_REQUEST = re.compile(r'(?:定为|评为|评定为|几级|判[为定].{0,4}级|评级|规范|阈值|超标|多少毫米)')


def expand_reference_query(query: str) -> str:
    """Supply search terms only; the original question is retained in results."""
    if _FORMAL_REQUEST.search(query):
        return query
    if '裂缝' in query and _CRACK_ACTIVITY.search(query):
        return query + ' 裂缝位移监测 复测'
    if _WET_SURFACE.search(query) and _NO_FLOW.search(query):
        # Do not turn the negative flow mention into positive flow evidence.
        return _NO_FLOW.sub('无明流', query) + ' 渗漏湿润状态 现场观察'
    return query
