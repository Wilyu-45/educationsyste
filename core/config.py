import os

# 火山引擎API配置
VOLC_API_KEY = os.environ.get("VOLC_API_KEY", "")  # 替换为您的火山引擎API密钥，这是调用豆包视觉模型唯一需要的密钥
VOLC_SECRET_KEY = ""  # 豆包视觉模型API调用不需要Secret Key
VOLC_REGION = "cn-beijing"  # 火山引擎区域

# 火山引擎视觉模型配置
VOLC_VISION_MODELS = {
    "doubao-1.5-vision-pro-32k-250115": {
        "name": "豆包1.5视觉增强版",
        "max_tokens": 32000,
        "temperature": 0.7,
        "top_p": 0.9
    },
    "doubao-vision-pro-32k-241028": {
        "name": "豆包视觉增强版",
        "max_tokens": 32000,
        "temperature": 0.7,
        "top_p": 0.9
    },
    "doubao-vision-lite-32k-241015": {
        "name": "豆包视觉轻量版",
        "max_tokens": 32000,
        "temperature": 0.7,
        "top_p": 0.9
    }
}
#阿里云API配置
ALIYUN_API_KEY = os.environ.get("ALIYUN_API_KEY", "")  # 替换为您的阿里云API Key
ALIYUN_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"  # 阿里云API URL

# 硅基流动API配置
SILICON_FLOW_API_URL = "https://api.siliconflow.cn/v1/chat/completions"
API_KEY = os.environ.get("SILICON_FLOW_API_KEY", "")  # 替换为您的实际硅基流动API密钥

# Moonshot Kimi API配置
KIMI_API_KEY = os.environ.get("KIMI_API_KEY", "")  # 替换为您的实际Kimi API密钥
KIMI_BASE_URL = "https://api.moonshot.cn/v1"
KIMI_MODEL = "moonshot-v1-32k"  # 默认使用32k上下文窗口的模型
KIMI_TPM_LIMIT = 32000  # Kimi API的TPM限制

# 百度OCR API配置
BAIDU_API_KEY = os.environ.get("BAIDU_API_KEY", "")  # 替换为您的百度API Key
BAIDU_SECRET_KEY = os.environ.get("BAIDU_SECRET_KEY", "")  # 替换为您的百度Secret Key

# 百度千帆多模态配置
QIANFAN_API_KEY = os.environ.get("QIANFAN_API_KEY", "")  # 替换为您的千帆API Key
QIANFAN_SECRET_KEY = os.environ.get("QIANFAN_SECRET_KEY", "")  # 替换为您的千帆Secret Key
QIANFAN_MODEL = "ernie-4.5-8k-preview"  # 使用ERNIE 4.5-8K模型
QIANFAN_API_URL = "https://qianfan.bj.baidubce.com/v2/chat/completions"  # 千帆API聊天URL
QIANFAN_AUTH_URL = "https://aip.baidubce.com/oauth/2.0/token"  # 千帆API认证URL

# 硅基流动API支持的视觉语言模型
VISION_MODELS = {
    "qwen2-5-vl-32b": {
        "name": "通义千问2.5 VL 32B",
        "model_id": "Qwen/Qwen2.5-VL-32B-Instruct",
        "max_tokens": 4000
    },
    "qwen2-5-vl-72b": {
        "name": "通义千问2.5 VL 72B",
        "model_id": "Qwen/Qwen2.5-VL-72B-Instruct",
        "max_tokens": 4000
    },
    "qvq-72b-preview": {
        "name": "QVQ 72B Preview",
        "model_id": "Qwen/QVQ-72B-Preview",
        "max_tokens": 4000
    },
    "qwen2-vl-72b": {
        "name": "通义千问2 VL 72B",
        "model_id": "Qwen/Qwen2-VL-72B-Instruct",
        "max_tokens": 4000
    },
    "pro-qwen2-vl-7b": {
        "name": "Pro 通义千问2 VL 7B",
        "model_id": "Pro/Qwen/Qwen2-VL-7B-Instruct",
        "max_tokens": 4000
    },
    "pro-qwen2-5-vl-7b": {
        "name": "Pro 通义千问2.5 VL 7B",
        "model_id": "Pro/Qwen/Qwen2.5-VL-7B-Instruct",
        "max_tokens": 4000
    },
    "deepseek-vl2": {
        "name": "DeepSeek VL2",
        "model_id": "deepseek-ai/deepseek-vl2",
        "max_tokens": 4000
    }
}

# 文本模型列表（用于OCR模式）
TEXT_MODELS = {
    "deepseek-v3": {
        "name": "DeepSeek V3",
        "model_id": "deepseek-ai/DeepSeek-V3",
        "max_tokens": 4000
    },
    "deepseek-r1": {
        "name": "DeepSeek R1",
        "model_id": "deepseek-ai/DeepSeek-R1",
        "max_tokens": 4000
    },
    "pro-deepseek-v3": {
        "name": "Pro DeepSeek V3",
        "model_id": "Pro/deepseek-ai/DeepSeek-V3",
        "max_tokens": 4000
    },
    "pro-deepseek-r1": {
        "name": "Pro DeepSeek R1",
        "model_id": "Pro/deepseek-ai/DeepSeek-R1",
        "max_tokens": 4000
    },
    "deepseek-v2-5": {
        "name": "DeepSeek V2.5",
        "model_id": "deepseek-ai/DeepSeek-V2.5",
        "max_tokens": 4000
    },
    "qwen2-5-72b": {
        "name": "通义千问2.5 72B",
        "model_id": "Qwen/Qwen2.5-72B-Instruct",
        "max_tokens": 4000
    },
    "qwen2-5-72b-128k": {
        "name": "通义千问2.5 72B 128K",
        "model_id": "Qwen/Qwen2.5-72B-Instruct-128K",
        "max_tokens": 8000
    },
    "qwen2-5-32b": {
        "name": "通义千问2.5 32B",
        "model_id": "Qwen/Qwen2.5-32B-Instruct",
        "max_tokens": 4000
    },
    "qwen2-5-14b": {
        "name": "通义千问2.5 14B",
        "model_id": "Qwen/Qwen2.5-14B-Instruct",
        "max_tokens": 4000
    },
    "qwen2-5-7b": {
        "name": "通义千问2.5 7B",
        "model_id": "Qwen/Qwen2.5-7B-Instruct",
        "max_tokens": 4000
    },
    "pro-qwen2-5-7b": {
        "name": "Pro 通义千问2.5 7B",
        "model_id": "Pro/Qwen/Qwen2.5-7B-Instruct",
        "max_tokens": 4000
    },
    "qwen2-5-coder-32b": {
        "name": "通义千问2.5 Coder 32B",
        "model_id": "Qwen/Qwen2.5-Coder-32B-Instruct",
        "max_tokens": 4000
    },
    "qwen2-5-coder-7b": {
        "name": "通义千问2.5 Coder 7B",
        "model_id": "Qwen/Qwen2.5-Coder-7B-Instruct",
        "max_tokens": 4000
    },
    "qwen2-7b": {
        "name": "通义千问2 7B",
        "model_id": "Qwen/Qwen2-7B-Instruct",
        "max_tokens": 4000
    },
    "pro-qwen2-7b": {
        "name": "Pro 通义千问2 7B",
        "model_id": "Pro/Qwen/Qwen2-7B-Instruct",
        "max_tokens": 4000
    },
    "qwen2-1-5b": {
        "name": "通义千问2 1.5B",
        "model_id": "Qwen/Qwen2-1.5B-Instruct",
        "max_tokens": 4000
    },
    "pro-qwen2-1-5b": {
        "name": "Pro 通义千问2 1.5B",
        "model_id": "Pro/Qwen/Qwen2-1.5B-Instruct",
        "max_tokens": 4000
    },
    "qwq-32b": {
        "name": "QwQ 32B",
        "model_id": "Qwen/QwQ-32B",
        "max_tokens": 4000
    },
    "qwq-32b-preview": {
        "name": "QwQ 32B Preview",
        "model_id": "Qwen/QwQ-32B-Preview",
        "max_tokens": 4000
    },
    "internlm2-5-7b": {
        "name": "书生2.5 7B",
        "model_id": "internlm/internlm2_5-7b-chat",
        "max_tokens": 4000
    },
    "internlm2-5-20b": {
        "name": "书生2.5 20B",
        "model_id": "internlm/internlm2_5-20b-chat",
        "max_tokens": 4000
    },
    "telecha2": {
        "name": "TeleChat2",
        "model_id": "TeleAI/TeleChat2",
        "max_tokens": 4000
    },
    "glm-4-9b": {
        "name": "智谱GLM-4 9B",
        "model_id": "THUDM/glm-4-9b-chat",
        "max_tokens": 4000
    },
    "pro-glm-4-9b": {
        "name": "Pro 智谱GLM-4 9B",
        "model_id": "Pro/THUDM/glm-4-9b-chat",
        "max_tokens": 4000
    },
    "pro-chatglm3-6b": {
        "name": "Pro ChatGLM3 6B",
        "model_id": "Pro/THUDM/chatglm3-6b",
        "max_tokens": 4000
    },
    "deepseek-r1-distill-qwen-32b": {
        "name": "DeepSeek R1 Distill Qwen 32B",
        "model_id": "deepseek-ai/DeepSeek-R1-Distill-Qwen-32B",
        "max_tokens": 4000
    },
    "deepseek-r1-distill-qwen-14b": {
        "name": "DeepSeek R1 Distill Qwen 14B",
        "model_id": "deepseek-ai/DeepSeek-R1-Distill-Qwen-14B",
        "max_tokens": 4000
    },
    "deepseek-r1-distill-qwen-7b": {
        "name": "DeepSeek R1 Distill Qwen 7B",
        "model_id": "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B",
        "max_tokens": 4000
    },
    "pro-deepseek-r1-distill-qwen-7b": {
        "name": "Pro DeepSeek R1 Distill Qwen 7B",
        "model_id": "Pro/deepseek-ai/DeepSeek-R1-Distill-Qwen-7B",
        "max_tokens": 4000
    },
    "deepseek-r1-distill-qwen-1-5b": {
        "name": "DeepSeek R1 Distill Qwen 1.5B",
        "model_id": "deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B",
        "max_tokens": 4000
    },
    "pro-deepseek-r1-distill-qwen-1-5b": {
        "name": "Pro DeepSeek R1 Distill Qwen 1.5B",
        "model_id": "Pro/deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B",
        "max_tokens": 4000
    }
}

# Function Calling功能
FUNCTION_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_web",
            "description": "Search the web for information about a query",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "The search query",
                    }
                },
                "required": ["query"]
            },
        }
    },
]
