from django.shortcuts import render
from django.http import JsonResponse, StreamingHttpResponse
from django.views.decorators.csrf import csrf_exempt
import requests
from docx import Document
import io
import os
import base64
import re
import fitz  # PyMuPDF，用于处理PDF
import tempfile
from io import BytesIO
from PIL import Image
import time
import json
from pathlib import Path
import logging
import threading
from datetime import datetime, timedelta
from queue import Queue
import uuid
import hmac
import hashlib
import sys
import traceback

# 导入配置
# 使用绝对导入方式，先添加当前目录到路径
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)
import config as cfg

# 辅助函数: 确保数据为字节格式
def ensure_bytes(data):
    """确保数据是字节格式"""
    if isinstance(data, str):
        return data.encode('utf-8')
    elif isinstance(data, bytes):
        return data
    else:
        try:
            return bytes(data)
        except Exception as e:
            logger.error(f"转换为字节数据失败: {str(e)}")
            raise ValueError(f"无法将数据转换为字节格式: {str(e)}")

# 导入所有配置变量
VOLC_API_KEY = cfg.VOLC_API_KEY
VOLC_SECRET_KEY = cfg.VOLC_SECRET_KEY
VOLC_REGION = cfg.VOLC_REGION
VOLC_VISION_MODELS = cfg.VOLC_VISION_MODELS
SILICON_FLOW_API_URL = cfg.SILICON_FLOW_API_URL
API_KEY = cfg.API_KEY
KIMI_API_KEY = cfg.KIMI_API_KEY
KIMI_BASE_URL = cfg.KIMI_BASE_URL
KIMI_MODEL = cfg.KIMI_MODEL
KIMI_TPM_LIMIT = cfg.KIMI_TPM_LIMIT
BAIDU_API_KEY = cfg.BAIDU_API_KEY
BAIDU_SECRET_KEY = cfg.BAIDU_SECRET_KEY
# 添加百度千帆配置
QIANFAN_API_KEY = cfg.QIANFAN_API_KEY
QIANFAN_SECRET_KEY = cfg.QIANFAN_SECRET_KEY
QIANFAN_MODEL = cfg.QIANFAN_MODEL
QIANFAN_API_URL = cfg.QIANFAN_API_URL
QIANFAN_AUTH_URL = cfg.QIANFAN_AUTH_URL
VISION_MODELS = cfg.VISION_MODELS
TEXT_MODELS = cfg.TEXT_MODELS
FUNCTION_TOOLS = cfg.FUNCTION_TOOLS
ALIYUN_API_KEY = cfg.ALIYUN_API_KEY
ALIYUN_URL = cfg.ALIYUN_URL
# 配置日志记录
logger = logging.getLogger(__name__)

# Kimi API 限流控制
kimi_api_lock = threading.Lock()
kimi_api_queue = Queue()

# Kimi API令牌桶限流器
class KimiRateLimiter:
    def __init__(self):
        self.lock = threading.Lock()
        self.api_calls = []
        self.last_clean_time = datetime.now()

    def can_make_request(self, estimated_tokens=1000):
        """判断是否可以发起请求，基于TPM限制"""
        with self.lock:
            now = datetime.now()
            
            # 清理一分钟前的API调用记录
            if (now - self.last_clean_time).total_seconds() > 60:
                one_minute_ago = now - timedelta(minutes=1)
                self.api_calls = [call for call in self.api_calls if call > one_minute_ago]
                self.last_clean_time = now
            
            # 计算当前分钟内已使用的令牌数
            current_tokens = sum(1000 for _ in self.api_calls)  # 假设每次调用平均消耗1000个令牌
            
            # 检查是否超过TPM限制
            if current_tokens + estimated_tokens > KIMI_TPM_LIMIT:
                return False
            
            # 记录本次调用
            self.api_calls.append(now)
            return True

    def wait_for_capacity(self, estimated_tokens=1000, max_wait_seconds=30):
        """等待直到有足够的容量发起请求，最多等待指定的秒数"""
        wait_start = datetime.now()
        while (datetime.now() - wait_start).total_seconds() < max_wait_seconds:
            if self.can_make_request(estimated_tokens):
                return True
            time.sleep(1)  # 等待1秒后再次检查
        return False  # 超过最大等待时间

# 初始化限流器
kimi_rate_limiter = KimiRateLimiter()

"""
扩展流式输出说明:
本系统使用Server-Sent Events (SSE)技术实现流式输出。
流程如下:
1. 前端使用EventSource创建到服务器的连接
2. 后端使用StreamingHttpResponse返回流式响应
3. 每次模型生成新内容，后端发送一个事件
4. 前端接收事件并实时更新页面

数据格式:
每个事件是一个JSON对象，包含以下字段:
- content: 当前输出的文本片段
- done: 是否完成生成
- download_url: (可选)完成时提供下载链接
- processing_method: 处理方法(vision/ocr/text)
- error: (可选)如果发生错误，提供错误信息
"""

# 创建临时目录
TEMP_DIR = Path(tempfile.gettempdir()) / "edu_system_temp"
TEMP_DIR.mkdir(parents=True, exist_ok=True)

# 创建结果目录
RESULT_DIR = Path("media") / "ocr_results"
RESULT_DIR.mkdir(parents=True, exist_ok=True)

# 保存文本结果到文件的辅助函数
def save_text_to_file(content, filename, directory=RESULT_DIR):
    """将文本内容保存到文件，确保UTF-8编码正确且没有BOM标记"""
    try:
        # 确保目录存在
        if not os.path.exists(directory):
            os.makedirs(directory, exist_ok=True)
            
        file_path = os.path.join(directory, filename)
        
        # 使用utf-8编码保存，不添加BOM标记
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(content)
            
        # 返回相对URL路径
        return f"/media/ocr_results/{filename}"
    except Exception as e:
        logger.error(f"保存文件失败: {str(e)}")
        return None

# 获取默认视觉模型
def get_vision_model(model_key=None):
    """根据model_key获取视觉模型配置，如果未提供或不存在则返回默认模型"""
    if model_key and model_key in VISION_MODELS:
        return VISION_MODELS[model_key]
    return VISION_MODELS["qwen-vl-plus"]  # 默认使用通义千问VL增强版

# 获取默认文本模型
def get_text_model(model_key=None):
    """根据model_key获取文本模型配置，如果未提供或不存在则返回默认模型"""
    if model_key and model_key in TEXT_MODELS:
        return TEXT_MODELS[model_key]
    return TEXT_MODELS["deepseek-v3"]  # 默认使用DeepSeek V3

def index(request):
    """渲染主页"""
    return render(request, 'core/index.html')

def get_access_token():
    """获取百度OCR API访问令牌"""
    try:
        url = f"https://aip.baidubce.com/oauth/2.0/token?grant_type=client_credentials&client_id={BAIDU_API_KEY}&client_secret={BAIDU_SECRET_KEY}"
        
        response = requests.get(url, timeout=10)
        response_json = response.json()
        
        if response.status_code == 200 and 'access_token' in response_json:
            logger.info("成功获取百度OCR access_token")
            return response_json.get("access_token")
        else:
            error_msg = response_json.get('error_description', '未知错误')
            logger.error(f"获取百度OCR access_token失败: {error_msg}")
            return None
    except requests.exceptions.Timeout:
        logger.error("获取百度OCR access_token超时")
        return None
    except requests.exceptions.RequestException as e:
        logger.error(f"获取百度OCR access_token网络错误: {str(e)}")
        return None
    except Exception as e:
        logger.error(f"获取百度OCR access_token发生未知错误: {str(e)}")
        return None

def preprocess_image(image_path):
    """对图像进行预处理以提高OCR准确性"""
    try:
        img = Image.open(image_path)
        
        # 转换为灰度图像
        img = img.convert('L')
        
        # 调整对比度
        from PIL import ImageEnhance
        enhancer = ImageEnhance.Contrast(img)
        img = enhancer.enhance(2.0)  # 增强对比度
        
        # 保存处理后的图像
        processed_path = os.path.join(TEMP_DIR, f"processed_{os.path.basename(image_path)}")
        img.save(processed_path)
        return processed_path
    except Exception as e:
        logger.error(f"图像预处理失败: {str(e)}")
        return image_path

def process_image_with_baidu_ocr(image_data):
    """使用百度OCR API处理图像，区分印刷体和手写体，识别试题和学生答案"""
    # 重试获取access_token
    for attempt in range(3):  # 最多尝试3次
        access_token = get_access_token()
        if access_token:
            break
        logger.warning(f"获取百度OCR access_token失败，尝试第{attempt + 1}次重试")
        time.sleep(1)  # 等待1秒后重试
    
    if not access_token:
        logger.error("多次尝试获取百度OCR access_token均失败")
        return "无法获取百度OCR授权令牌，请检查API密钥配置或网络连接"
    
    # 创建临时文件
    temp_image_path = os.path.join(TEMP_DIR, f"temp_image_{int(time.time())}.jpg")
    processed_img_path = None
    
    try:
        # 保存图像数据
        with open(temp_image_path, "wb") as f:
            f.write(image_data)
        
        # 预处理图像
        processed_img_path = preprocess_image(temp_image_path)
        
        # 读取图像文件
        with open(processed_img_path, "rb") as f:
            image_bytes = f.read()
        
        # 编码图像
        image_base64 = base64.b64encode(image_bytes).decode('utf-8')
        
        # 1. 先调用通用文字识别（含位置信息）API
        general_ocr_url = f"https://aip.baidubce.com/rest/2.0/ocr/v1/general?access_token={access_token}"
        
        headers = {
            'Content-Type': 'application/x-www-form-urlencoded'
        }
        
        data = {
            'image': image_base64,
            'language_type': 'CHN_ENG',
            'detect_direction': 'true',
            'probability': 'true',
            'vertexes_location': 'true',  # 获取文字框顶点位置
        }
        
        general_response = requests.post(general_ocr_url, headers=headers, data=data)
        
        # 2. 调用手写文字识别API
        handwriting_ocr_url = f"https://aip.baidubce.com/rest/2.0/ocr/v1/handwriting?access_token={access_token}"
        handwriting_response = requests.post(handwriting_ocr_url, headers=headers, data=data)
        
        # 如果至少有一个请求成功
        if general_response.status_code == 200 or handwriting_response.status_code == 200:
            # 提取位置信息和文本内容
            text_blocks = []
            
            # 处理印刷体识别结果
            if general_response.status_code == 200:
                general_result = general_response.json()
                if 'words_result' in general_result and len(general_result['words_result']) > 0:
                    for item in general_result['words_result']:
                        if 'location' in item:
                            # 获取位置信息
                            location = item['location']
                            top = location.get('top', 0)
                            left = location.get('left', 0)
                            width = location.get('width', 0)
                            height = location.get('height', 0)
                            
                            # 计算区域大小和位置特征
                            area = width * height
                            font_size = height
                            
                            # 根据特征判断是否为试题（通常试题位于上方、字体较大或较规整）
                            is_question = True  # 默认标记为试题
                            
                            # 添加到结果集
                            text_blocks.append({
                                'text': item['words'],
                                'top': top,
                                'left': left,
                                'width': width,
                                'height': height,
                                'area': area,
                                'font_size': font_size,
                                'type': 'printed',  # 标记为印刷体
                                'is_question': is_question,  # 初步判断是否为试题
                                'probability': item.get('probability', {}).get('average', 0)  # 识别准确度
                            })
            
            # 处理手写体识别结果
            if handwriting_response.status_code == 200:
                handwriting_result = handwriting_response.json()
                if 'words_result' in handwriting_result and len(handwriting_result['words_result']) > 0:
                    for item in handwriting_result['words_result']:
                        if 'location' in item:
                            # 获取位置信息
                            location = item['location']
                            top = location.get('top', 0)
                            left = location.get('left', 0)
                            width = location.get('width', 0)
                            height = location.get('height', 0)
                            
                            # 计算区域大小和位置特征
                            area = width * height
                            font_size = height
                            
                            # 手写体通常是学生答案
                            is_question = False
                            
                            # 添加到结果集
                            text_blocks.append({
                                'text': item['words'],
                                'top': top,
                                'left': left,
                                'width': width,
                                'height': height,
                                'area': area,
                                'font_size': font_size,
                                'type': 'handwritten',  # 标记为手写体
                                'is_question': is_question,  # 标记为答案
                                'probability': item.get('probability', {}).get('average', 0)  # 识别准确度
                            })
            
            # 按照垂直位置排序文本块
            text_blocks.sort(key=lambda x: x['top'])
            
            # 进一步分析文本块，更准确地区分试题和答案
            # 基本规则：
            # 1. 上方的通常是试题，下方的通常是答案
            # 2. 印刷体通常是试题，手写体通常是答案
            # 3. 字体较大的通常是试题标题
            
            # 计算版面的平均高度，用于确定行间距
            if text_blocks:
                avg_height = sum(block['height'] for block in text_blocks) / len(text_blocks)
                
                # 找出所有印刷体文本块中字体最大的，可能是标题或题干
                printed_blocks = [block for block in text_blocks if block['type'] == 'printed']
                if printed_blocks:
                    max_font_size = max(block['font_size'] for block in printed_blocks)
                    
                    # 对每个文本块重新判断是否为试题
                    for block in text_blocks:
                        # 手写体大概率是答案
                        if block['type'] == 'handwritten':
                            block['is_question'] = False
                        # 印刷体且字体较大，可能是题干
                        elif block['font_size'] > max_font_size * 0.8:
                            block['is_question'] = True
                        # 通常上半部分是题目，下半部分是答案
                        else:
                            # 简单地用垂直位置来判断
                            # 可以调整这个比例来适应不同的试卷布局
                            image_center = (text_blocks[-1]['top'] + text_blocks[0]['top']) / 2
                            block['is_question'] = block['top'] < image_center
            
            # 构建结构化输出
            structured_text = "【试题内容】\n"
            for block in text_blocks:
                if block['is_question']:
                    structured_text += f"{block['text']}\n"
            
            structured_text += "\n【学生答案】\n"
            for block in text_blocks:
                if not block['is_question']:
                    structured_text += f"{block['text']}\n"
            
            logger.info(f"成功识别文本，共 {len(text_blocks)} 个文本块，其中试题 {sum(1 for b in text_blocks if b['is_question'])} 块，答案 {sum(1 for b in text_blocks if not b['is_question'])} 块")
            return structured_text
        else:
            error_msg = f"OCR请求失败，通用识别状态码: {general_response.status_code}, 手写识别状态码: {handwriting_response.status_code}"
            logger.error(error_msg)
            return f"OCR识别失败: {error_msg}"
            
    except Exception as e:
        logger.error(f"处理图片时出错，错误: {str(e)}")
        return f"处理图片时出错: {str(e)}"
    finally:
        # 清理临时文件
        try:
            if os.path.exists(temp_image_path):
                os.remove(temp_image_path)
            if processed_img_path and processed_img_path != temp_image_path and os.path.exists(processed_img_path):
                os.remove(processed_img_path)
        except Exception as e:
            logger.error(f"删除临时文件失败，错误: {str(e)}")

def search_web(query):
    """调用搜索API获取相关结果"""
    try:
        # 使用搜索API
        search_api_url = "https://serpapi.com/search"
        search_api_key = "YOUR_SEARCH_API_KEY"  # 替换为您的实际API密钥
        
        params = {
            "q": query,
            "api_key": search_api_key,
            "engine": "google"
        }
        
        response = requests.get(search_api_url, params=params)
        search_results = response.json()
        
        # 提取前3个结果
        results = []
        if "organic_results" in search_results:
            for result in search_results["organic_results"][:3]:
                results.append({
                    "title": result.get("title", ""),
                    "link": result.get("link", ""),
                    "snippet": result.get("snippet", "")
                })
        
        return results
    except Exception as e:
        logger.error(f"网络搜索失败: {str(e)}")
        return []

def extract_images_from_docx(docx_file):
    """从DOCX文件中提取图像"""
    try:
        # 创建临时文件
        file_name = docx_file.name
        temp_file_path = os.path.join(TEMP_DIR, file_name)
        
        # 保存文件内容到临时文件
        docx_file.seek(0)  # 重置文件指针
        with open(temp_file_path, "wb") as f:
            f.write(docx_file.read())
        
        # 使用临时文件打开文档
        doc = Document(temp_file_path)
        images = []
        
        for rel in doc.part.rels.values():
            if "image" in rel.target_ref:
                image_data = rel.target_part.blob
                images.append(BytesIO(image_data))
        
        return images
    except Exception as e:
        logger.error(f"提取DOCX图像失败: {str(e)}")
        return []
    finally:
        # 清理临时文件
        if 'temp_file_path' in locals() and os.path.exists(temp_file_path):
            os.remove(temp_file_path)

def extract_images_from_pdf(pdf_data):
    """从PDF文件中提取图像"""
    try:
        # 确保pdf_data是字节数据
        pdf_data = ensure_bytes(pdf_data)
        
        pdf_document = fitz.open(stream=pdf_data, filetype="pdf")
        images = []
        
        for page_num in range(len(pdf_document)):
            page = pdf_document[page_num]
            image_list = page.get_images(full=True)
            
            for img_index, img_info in enumerate(image_list):
                xref = img_info[0]
                base_image = pdf_document.extract_image(xref)
                image_bytes = base_image["image"]
                images.append(BytesIO(image_bytes))
        
        return images
    except Exception as e:
        logger.error(f"从PDF提取图像失败: {str(e)}")
        return []

def extract_text_with_ocr(image_data):
    """使用OCR从图像中提取文本"""
    return process_image_with_baidu_ocr(image_data)

def extract_text_with_vision_model(image_data, prompt="", task_type="analysis", model_key="qwen2-vl-72b"):
    """使用视觉语言模型从图像中提取内容并直接分析或推荐试题"""
    try:
        # 读取图像并转换为Base64
        image_base64 = base64.b64encode(image_data).decode('utf-8')
        
        # 获取选择的视觉模型配置
        vision_model_config = get_vision_model(model_key)
        vision_model = vision_model_config["model_id"]
        max_tokens = vision_model_config["max_tokens"]
        
        logger.info(f"使用视觉模型: {vision_model} ({model_key}) 处理任务类型: {task_type}")
        
        # 根据任务类型构建系统提示和用户提示
        if task_type == "analysis":
            system_prompt = """你是一个专业的教育助手，能够从试题图像中识别内容并进行分析批改，给出详细的改进建议。
请按照以下格式进行分析：
1. 题目内容：识别并列出试题的完整内容
2. 答案评析：分析学生的回答，指出正确之处和错误之处
3. 评分：给出一个合理的分数和评分依据
4. 改进建议：针对错误之处，提供具体且有教育意义的改进建议
5. 知识要点：列出与此题相关的关键知识点和学习资源
"""
            user_prompt = prompt if prompt else "请分析这张试题图片，识别试题内容，评分并给出详细批改意见和改进建议。请尽可能清晰地识别图片中的所有文字内容，包括题目描述、学生答案等。"
        else:  # recommend
            system_prompt = """你是一个专业的教育助手，能够根据学生的试题作答情况，推荐适合的同类型试题。
推荐的试题应当以下列格式呈现：
题目1：[题目内容]
参考答案：[标准答案]
难度：[简单/中等/困难]
知识点：[相关知识点]

题目2：[题目内容]
...

请确保推荐5道题目，难度应逐步提升，涵盖相同的知识点，但形式可以有所变化，以帮助学生从不同角度巩固知识。"""
            user_prompt = prompt if prompt else "请根据这张试题图片中的内容和答题情况，推荐5道类似难度和知识点的练习题，以标准试题格式呈现，包含题目描述和参考答案。请先仔细识别图中的题目内容和知识点。"
        
        # 使用硅基流动API
        headers = {
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json"
        }
        
        # 构建包含图像的消息
        messages = [
            {
                "role": "system",
                "content": system_prompt
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{image_base64}"
                        }
                    },
                    {
                        "type": "text",
                        "text": user_prompt
                    }
                ]
            }
        ]
        
        payload = {
            "model": vision_model,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": max_tokens
        }
        
        # 发送请求到硅基流动API
        response = requests.post(
            SILICON_FLOW_API_URL,
            headers=headers,
            json=payload,
            timeout=60
        )
        
        # 提取模型的回答
        if response.status_code == 200:
            result = response.json()['choices'][0]['message']['content']
            return result
        else:
            error_msg = f"API调用失败，状态码：{response.status_code}，响应：{response.text}"
            logger.error(error_msg)
            return f"视觉模型处理失败: {error_msg}"
    
    except Exception as e:
        logger.error(f"使用视觉模型处理图像失败: {str(e)}")
        return f"视觉模型处理失败: {str(e)}"

def clean_xml_content(text):
    """
    增强版XML/HTML内容清理，彻底移除所有标签和特殊结构
    """
    try:
        import re
        
        # 替换常见的非打印字符和控制字符
        text = re.sub(r'[\x00-\x1F\x7F-\x9F]+', '', text)
        
        # 1. 先移除所有XML注释
        text = re.sub(r'<!--.*?-->', '', text, flags=re.DOTALL)
        
        # 2. 移除CDATA部分
        text = re.sub(r'<!\[CDATA\[.*?\]\]>', '', text, flags=re.DOTALL)
        
        # 3. 移除DOCTYPE声明
        text = re.sub(r'<!DOCTYPE[^>]*>', '', text, flags=re.DOTALL)
        
        # 4. 移除所有XML/HTML标签，但保留其中的文本内容
        text = re.sub(r'<([a-z][a-z0-9]*)[^>]*?(/?)>', r'\2', text, flags=re.IGNORECASE)
        text = re.sub(r'</([a-z][a-z0-9]*)[^>]*?>', '', text, flags=re.IGNORECASE)
        
        # 5. 彻底清除任何剩余的尖括号内容
        text = re.sub(r'<[^>]*?>', '', text)
        
        # 6. 替换XML实体引用
        xml_entities = {
            '&lt;': '<', '&gt;': '>', '&amp;': '&', 
            '&quot;': '"', '&apos;': "'", '&#39;': "'",
            '&#x27;': "'", '&#x2F;': '/', '&#x2f;': '/',
            '&#x0D;': '\r', '&#x0A;': '\n'
        }
        for entity, replacement in xml_entities.items():
            text = text.replace(entity, replacement)
        
        # 7. 替换数字实体引用 (如 &#123;)
        text = re.sub(r'&#(\d+);', lambda m: chr(int(m.group(1))), text)
        
        # 8. 替换十六进制实体引用 (如 &#x7B;)
        text = re.sub(r'&#[xX]([0-9a-fA-F]+);', lambda m: chr(int(m.group(1), 16)), text)
        
        # 9. 规范化空白字符
        text = re.sub(r'\s+', ' ', text)
        
        # 10. 删除多余的空白
        text = text.strip()
        
        return text
    except Exception as e:
        logger.error(f"清理XML内容失败: {str(e)}")
        return text

def extract_text_from_file(file_data, file_name):
    """从文件中提取文本内容"""
    temp_file_path = None
    
    try:
        # 确保输入是字节数据
        try:
            file_data = ensure_bytes(file_data)
        except Exception as e:
            logger.error(f"读取文件内容失败: {str(e)}")
            return None
        
        file_extension = os.path.splitext(file_name)[1].lower()
        logger.info(f"处理文件: {file_name}，扩展名: {file_extension}")
        
        # 创建临时文件
        temp_file_path = os.path.join(TEMP_DIR, file_name)
        with open(temp_file_path, "wb") as f:
            f.write(file_data)
        
        # 处理不同类型的文件
        # 处理PDF文件
        if file_extension == '.pdf':
            try:
                doc = fitz.open(temp_file_path)
                text = ""
                for page in doc:
                    text += page.get_text()
                
                # 清理和预处理文本
                text = clean_text_content(text)
                logger.info(f"成功从PDF提取文本，长度: {len(text)}")
                return text
            except Exception as e:
                logger.error(f"处理PDF文件失败: {str(e)}")
                return f"无法从PDF提取文本: {str(e)}"
        
        # 处理Word文档
        elif file_extension in ['.docx', '.doc']:
            if file_extension == '.docx':
                try:
                    # 使用python-docx处理.docx文件
                    doc = Document(temp_file_path)
                    paragraphs = []
                    
                    # 提取段落文本
                    for para in doc.paragraphs:
                        if para.text.strip():
                            paragraphs.append(para.text)
                    
                    # 提取表格文本
                    for table in doc.tables:
                        for row in table.rows:
                            for cell in row.cells:
                                if cell.text.strip():
                                    paragraphs.append(cell.text)
                    
                    # 合并文本
                    text = "\n\n".join(paragraphs)
                    
                    # 清理和预处理文本
                    text = clean_text_content(text)
                    logger.info(f"成功使用python-docx提取文本，长度: {len(text)}")
                    return text
                except Exception as e:
                    logger.warning(f"python-docx方法失败: {str(e)}")
            
            # 尝试使用其他方法（如antiword或转图像方法）处理.doc文件
            # 首先尝试docx2txt，它可以处理一些.docx和.doc文件
            try:
                import docx2txt
                text = docx2txt.process(temp_file_path)
                if text and text.strip():
                    # 清理和预处理文本
                    text = clean_text_content(text)
                    logger.info(f"成功使用docx2txt提取文本，长度: {len(text)}")
                    return text
            except ImportError:
                logger.warning("docx2txt库不可用，跳过此方法")
            except Exception as e:
                logger.warning(f"docx2txt方法失败: {str(e)}")
            
            # 使用图像转换方法（如果文本提取失败）
            logger.info("尝试使用基于图像的OCR处理Word文档")
            return image_based_document_ocr(file_data, file_name)
        
        # 处理文本文件
        elif file_extension == '.txt':
            try:
                with open(temp_file_path, 'r', encoding='utf-8', errors='ignore') as f:
                    content = f.read()
                logger.info(f"成功从文本文件提取内容，长度: {len(content)}")
                return content
            except Exception as e:
                logger.error(f"处理文本文件失败: {str(e)}")
                return f"无法读取文本文件: {str(e)}"
        
        # 处理图像文件
        elif file_extension in ['.jpg', '.jpeg', '.png', '.bmp', '.tiff', '.webp', '.gif']:
            try:
                # 使用OCR处理图像
                text = process_image_with_baidu_ocr(file_data)
                if text:
                    logger.info(f"成功使用OCR从图像提取文本，长度: {len(text)}")
                    return text
                else:
                    return "OCR无法从图像中提取有效文本"
            except Exception as e:
                logger.error(f"处理图像文件失败: {str(e)}")
                return f"图像处理失败: {str(e)}"
        
        # 其他类型的文件
        else:
            return f"不支持的文件格式: {file_extension}，请使用PDF、Word、文本或图像文件"
    
    except Exception as e:
        logger.error(f"从文件提取文本失败: {str(e)}")
        return f"文件处理失败: {str(e)}"
    finally:
        # 清理临时文件
        if temp_file_path and os.path.exists(temp_file_path):
            try:
                os.remove(temp_file_path)
            except Exception as e:
                logger.error(f"清理临时文件失败: {str(e)}")

def is_meaningful_text(text, min_words=5, max_special_char_ratio=0.3):
    """
    判断提取的文本是否有意义（不是乱码或无意义的特殊字符串）
    
    参数:
    - text: 待检测的文本
    - min_words: 最少需要包含的单词/中文词语数量
    - max_special_char_ratio: 特殊字符占比的最大阈值
    
    返回值:
    - 布尔值，表示文本是否有意义
    """
    if not text or len(text.strip()) < 10:
        return False
    
    # 计算文本中的特殊字符比例
    import re
    total_chars = len(text)
    # 汉字、英文字母、数字、常见标点符号
    normal_chars = len(re.findall(r'[\u4e00-\u9fa5a-zA-Z0-9.,;:!?，。；：！？、《》"''\\(\\)\\[\\]{}]', text))
    special_char_ratio = 1.0 - (normal_chars / total_chars if total_chars > 0 else 0)
    
    # 检查文本中是否包含足够的词语
    # 将文本分割成词语（空格分隔的英文单词或连续的中文字符）
    words = re.findall(r'[\u4e00-\u9fa5]+|[a-zA-Z]+', text)
    word_count = len(words)
    
    # 检查是否包含常见试题关键词（适用于中文试题）
    keywords = ['题目', '问题', '选择', '填空', '判断', '解答', '分析', '答案', '解释', '解析', '年级', '考试', '测验', '学生', '得分']
    has_keywords = any(keyword in text for keyword in keywords)
    
    # 字符分析 - 检查是否包含过多重复的相同字符
    char_counts = {}
    for char in text:
        if char in char_counts:
            char_counts[char] += 1
        else:
            char_counts[char] = 1
    
    # 获取出现频率最高的字符占比
    most_common_char_ratio = max(char_counts.values()) / total_chars if total_chars > 0 else 0
    
    # 判断文本是否有意义
    is_meaningful = (
        special_char_ratio <= max_special_char_ratio and
        word_count >= min_words and
        most_common_char_ratio < 0.5
    )
    
    # 如果包含关键词，降低对其他条件的要求
    if has_keywords and word_count >= 3:
        is_meaningful = True
    
    logger.debug(f"文本质量分析: 特殊字符比例={special_char_ratio:.2f}, 词语数量={word_count}, 最高频字符占比={most_common_char_ratio:.2f}, 有关键词={has_keywords}, 结果={is_meaningful}")
    
    return is_meaningful

def clean_text_content(text):
    """清理提取的文本内容，去除无意义的特殊字符和格式"""
    try:
        import re
        
        # 去除控制字符和不可打印字符（保留换行和制表符）
        text = re.sub(r'[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]', '', text)
        
        # 去除可能导致模型混淆的特殊Unicode字符
        text = re.sub(r'[\u2000-\u200F\u2028-\u202F\u205F-\u206F]', ' ', text)
        
        # 规范化空白字符（多个连续空白替换为单个空格，保留换行）
        text = re.sub(r' {2,}', ' ', text)
        text = re.sub(r'\t{2,}', '\t', text)
        
        # 处理可能的特殊情况
        # 替换重复的标点符号
        text = re.sub(r'[.,;:!?，。；：！？]{2,}', lambda m: m.group(0)[0], text)
        
        # 去除行首行尾的特殊字符
        lines = text.split('\n')
        cleaned_lines = []
        for line in lines:
            line = line.strip()
            # 去除行首行尾的特殊标点和符号
            line = re.sub(r'^[^\w\u4e00-\u9fa5]+', '', line)
            line = re.sub(r'[^\w\u4e00-\u9fa5]+$', '', line)
            if line:  # 只保留非空行
                cleaned_lines.append(line)
        
        # 重新组合文本，使用换行符连接
        cleaned_text = '\n'.join(cleaned_lines)
        
        # 替换连续的换行符
        cleaned_text = re.sub(r'\n{3,}', '\n\n', cleaned_text)
        
        return cleaned_text.strip()
    except Exception as e:
        logger.error(f"清理文本内容失败: {str(e)}")
        return text  # 如果处理失败，返回原始文本

def preprocess_extracted_text(text):
    """
    对提取的文本进行预处理，去除乱码和无法识别的字符
    """
    if not text:
        return ""
    
    try:
        import re
        
        # 先检查是否包含XML/HTML标记，如果有则进行专门处理
        if re.search(r'</?[a-zA-Z][^>]*>', text):
            # 强化XML清理逻辑
            text = clean_xml_content(text)
        
        # 标准化空白字符
        text = re.sub(r'\s+', ' ', text)
        
        # 仅保留中文、英文、数字、常见标点符号和有限的特殊字符
        # 这将过滤掉大多数乱码和无法识别的字符
        clean_text = ""
        for char in text:
            # 中文字符、英文字母、数字和常见标点
            if re.match(r'[\u4e00-\u9fa5a-zA-Z0-9.,;:!?，。；：！？、《》"''\\(\\)\\[\\]{} \t\n\r]', char):
                clean_text += char
        
        # 如果过滤后文本太短，可能过滤掉了太多内容
        if len(clean_text) < len(text) * 0.3:
            # 尝试使用更宽松的过滤规则
            clean_text = ""
            for char in text:
                # 扩大允许的字符范围，但仍排除明显的乱码
                if ord(char) < 0xD800 or ord(char) > 0xDFFF:  # 排除 UTF-16 代理对
                    clean_text += char
        
        # 去除连续重复的相同字符（可能是乱码的特征）
        clean_text = re.sub(r'(.)\1{5,}', r'\1\1\1', clean_text)
        
        # 识别和处理常见的题目格式
        # 尝试识别题号模式（如1. 2. 或I. II.）并保持其格式
        clean_text = re.sub(r'(\d+[\.:、]|\([A-Za-z0-9]+\)|\[[A-Za-z0-9]+\]|[A-Za-z][\.:、])\s*', r'\n\1 ', clean_text)
        
        # 尝试识别选项（A. B. C. D.）
        clean_text = re.sub(r'\s*([A-D][\.:、])\s*', r'\n\1 ', clean_text)
        
        # 删除可能出现的连续标点符号
        clean_text = re.sub(r'[,.;:!?，。；：！？]{2,}', lambda m: m.group(0)[0], clean_text)
        
        # 删除不包含字母数字的短行
        lines = clean_text.split('\n')
        filtered_lines = []
        for line in lines:
            line = line.strip()
            # 保留包含字母数字的行或者看起来是标题的行
            if re.search(r'[a-zA-Z0-9\u4e00-\u9fa5]', line) or len(line) > 10:
                filtered_lines.append(line)
        
        # 重新组合文本
        final_text = '\n'.join(filtered_lines)
        
        # 如果处理后文本太短，尝试返回过滤较少的版本
        if len(final_text) < 100 and len(text) > 300:
            # 简单地去除明显的乱码字符
            simple_clean = re.sub(r'[\x00-\x1F\x7F-\x9F\uFFFD\uFFFE\uFFFF]', '', text)
            # 如果简单清理后的文本明显更长，则使用它
            if len(simple_clean) > len(final_text) * 2:
                final_text = simple_clean
        
        # 最终检查 - 确保没有任何XML类型的标记
        final_text = re.sub(r'</?[^>]+>', ' ', final_text)
        
        # 规范化空格和换行
        final_text = re.sub(r' {2,}', ' ', final_text)
        final_text = re.sub(r'\n{3,}', '\n\n', final_text)
        
        return final_text.strip()
    except Exception as e:
        logger.error(f"预处理文本失败: {str(e)}")
        return text  # 失败时返回原始文本

def is_text_problematic(text):
    """
    检查文本是否存在严重问题，如大量乱码或无法识别的字符
    
    返回:
        bool: 如果文本有问题返回True，否则返回False
    """
    if not text or len(text.strip()) < 20:
        return True
    
    try:
        import re
        
        # 计算特殊字符的比例
        special_chars = re.findall(r'[^\u4e00-\u9fa5a-zA-Z0-9\s.,;:!?，。；：！？、《》"''\\(\\)\\[\\]{}]', text)
        special_char_ratio = len(special_chars) / max(len(text), 1)
        
        # 计算常见标点和空白字符的比例
        punctuation_and_spaces = re.findall(r'[\s.,;:!?，。；：！？、《》"''\\(\\)\\[\\]{}]', text)
        punct_space_ratio = len(punctuation_and_spaces) / max(len(text), 1)
        
        # 计算重复字符的比例
        char_counts = {}
        for char in text:
            char_counts[char] = char_counts.get(char, 0) + 1
        
        if char_counts:
            most_common_char = max(char_counts.items(), key=lambda x: x[1])
            most_common_ratio = most_common_char[1] / len(text)
        else:
            most_common_ratio = 0
        
        # 判断标准：
        # 1. 特殊字符比例过高
        # 2. 标点和空格比例过高
        # 3. 某个字符重复出现过多
        logger.info(f"文本质量检查 - 特殊字符比例: {special_char_ratio:.2f}, 标点空格比例: {punct_space_ratio:.2f}, 最常见字符比例: {most_common_ratio:.2f}")
        
        # 检查是否含有足够的中文或英文字符
        chinese_chars = re.findall(r'[\u4e00-\u9fa5]', text)
        english_chars = re.findall(r'[a-zA-Z]', text)
        meaningful_char_ratio = (len(chinese_chars) + len(english_chars)) / max(len(text), 1)
        
        # 检查是否能分割出合理数量的词
        words = re.findall(r'[\u4e00-\u9fa5]+|[a-zA-Z]+', text)
        
        # 检查是否包含关键词（表明这是试题）
        exam_keywords = ['题目', '问题', '选择', '填空', '判断', '解答', '分析', '答案', '解释', '解析', '年级', '考试', '测验', '学生', '得分']
        has_keywords = any(keyword in text for keyword in exam_keywords)
        
        logger.info(f"文本质量检查 - 有意义字符比例: {meaningful_char_ratio:.2f}, 词数: {len(words)}, 包含关键词: {has_keywords}")
        
        return (special_char_ratio > 0.4 or 
                punct_space_ratio > 0.6 or 
                most_common_ratio > 0.3 or 
                meaningful_char_ratio < 0.3 or 
                len(words) < 10)
    except Exception as e:
        logger.error(f"检查文本问题失败: {str(e)}")
        return False  # 出错时假设文本没问题

def extract_text_with_volc_vision_model(image_data, prompt="", task_type="analysis", model_key="doubao-1.5-vision-pro-32k-250115"):
    """使用火山引擎视觉模型提取文本"""
    try:
        # 获取API配置
        model_config = VOLC_VISION_MODELS.get(model_key)
        if not model_config:
            logger.error(f"不支持的火山引擎视觉模型: {model_key}")
            return "不支持的模型类型，请检查火山引擎模型配置是否正确"
        
        # 检查火山引擎API密钥是否已设置
        if not VOLC_API_KEY or VOLC_API_KEY == "您的API_KEY":
            logger.error("火山引擎API Key未设置，无法使用豆包视觉模型")
            return "火山引擎API密钥未正确配置，请联系管理员设置正确的API密钥，或选择其他视觉模型（如千问VL系列）"
        
        # 设置基础提示词
        if task_type == "analysis":
            base_prompt = "你是一个专业的图像分析助手，请分析图片内容并提供详细的解释。"
            user_prompt = prompt if prompt else "请分析这张图片的内容，提取其中的关键信息。如果是试卷，请提取题目内容，分析题型和难度，并给出详细的批改意见。"
        elif task_type == "recommend":
            base_prompt = "你是一个专业的教育内容推荐助手，能够基于图片内容推荐相关的学习资源。"
            user_prompt = prompt if prompt else "请根据图片内容，推荐相关的教育资源和学习材料。如果是试卷，请根据题目内容和难度，推荐类似的练习题和学习方法。"
        else:
            base_prompt = "你是一个智能图像分析助手，请根据用户的需求处理图片内容。"
            user_prompt = prompt if prompt else "请分析这张图片并回答我的问题。"

        # 获取请求头 - 简化为只使用API Key的Bearer认证
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {VOLC_API_KEY}"
        }
        
        # 准备请求体
        request_body = {
            "model": model_key,
            "messages": [
                {
                    "role": "system",
                    "content": base_prompt
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": user_prompt
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{base64.b64encode(image_data).decode('utf-8')}"
                            }
                        }
                    ]
                }
            ],
            "parameters": {
                "max_tokens": model_config["max_tokens"],
                "temperature": model_config["temperature"],
                "top_p": model_config["top_p"]
            }
        }
        
        # 直接发送请求到火山引擎豆包视觉API
        response = requests.post(
            "https://ark.cn-beijing.volces.com/api/v3/chat/completions",
            headers=headers,
            json=request_body,
            timeout=60
        )
        
        if response.status_code == 200:
            result = response.json()
            content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
            logger.info(f"火山引擎视觉模型处理成功，任务类型：{task_type}")
            return content
        else:
            error_msg = f"火山引擎API请求失败: {response.text}"
            logger.error(error_msg)
            return error_msg
            
    except Exception as e:
        logger.error(f"火山引擎视觉模型处理失败: {str(e)}")
        return f"处理失败: {str(e)}"

def get_volc_client():
    """获取火山引擎API客户端请求头"""
    headers = {
        "Content-Type": "application/json",
        "X-Date": datetime.utcnow().strftime("%Y%m%dT%H%M%SZ"),
        "Host": "open.volcengineapi.com"
    }
    return headers

def get_volc_signature(api_key, secret_key, method, path, headers, body=""):
    """生成火山引擎API签名"""
    # 准备签名字符串
    string_to_sign = f"{method}\n{path}\n"
    for key, value in sorted(headers.items()):
        string_to_sign += f"{key}:{value}\n"
    string_to_sign += body
    
    # 计算签名
    signature = base64.b64encode(
        hmac.new(
            secret_key.encode('utf-8'),
            string_to_sign.encode('utf-8'),
            hashlib.sha256
        ).digest()
    ).decode('utf-8')
    
    return signature

@csrf_exempt
def test_baidu_ocr(request):
    """测试百度OCR功能"""
    if request.method != 'POST':
        return JsonResponse({'error': '只接受POST请求'}, status=405)
    
    # 检查文件是否上传
    if 'file' not in request.FILES:
        return JsonResponse({'error': '没有上传文件'}, status=400)
    
    file = request.FILES['file']
    file_content = file.read()
    
    # 仅处理图像文件
    file_extension = os.path.splitext(file.name)[1].lower()
    if file_extension not in ['.jpg', '.jpeg', '.png', '.bmp', '.tiff', '.webp', '.gif']:
        return JsonResponse({'error': f'不支持的图像格式: {file_extension}'}, status=400)
    
    try:
        # 获取文件处理方法
        processing_method = request.POST.get('processing_method', 'ocr')
        prompt = request.POST.get('prompt', '分析这张图片内容，并提供详细批改')
        
        # 处理图像
        if processing_method == 'ocr':
            result = extract_text_with_ocr(file_content)
        else:  # vision
            result = extract_text_with_vision_model(file_content, prompt)
        
        if result:
            return JsonResponse({'result': result})
        else:
            return JsonResponse({'error': '图像处理失败，未能识别文本'}, status=500)
            
    except Exception as e:
        logger.error(f"处理图像失败: {str(e)}")
        return JsonResponse({'error': f'处理图像失败: {str(e)}'}, status=500)

@csrf_exempt
def analysis_with_kimi(request):
    """使用Kimi API处理文件分析请求"""
    if request.method != 'POST':
        return JsonResponse({'error': '只接受POST请求'}, status=405)
    
    # 检查文件是否上传
    if 'file' not in request.FILES:
        return JsonResponse({'error': '没有上传文件'}, status=400)
    
    file = request.FILES['file']
    download_result = request.POST.get('download_result', 'false').lower() == 'true'  # 是否下载结果
    prompt = request.POST.get('prompt', '分析这份试题文件，识别内容，评分并给出详细批改意见和改进建议')  # 获取提示词
    
    try:
        # 读取文件内容
        file_data = file.read()
        file_name = file.name
        
        # 记录日志
        logger.info(f"使用Kimi API处理文件: {file_name}")
        
        # 检查文件类型
        file_extension = os.path.splitext(file_name)[1].lower()
        supported_extensions = ['.pdf', '.docx', '.doc', '.txt', '.jpg', '.jpeg', '.png', '.xlsx', '.xls']
        
        if file_extension not in supported_extensions:
            return JsonResponse({'error': f'不支持的文件格式: {file_extension}，支持的格式有: PDF, Word, TXT, Excel, JPG, PNG'}, status=400)
        
        # 准备临时文件路径
        temp_file_path = os.path.join(TEMP_DIR, file_name)
        with open(temp_file_path, 'wb') as f:
            f.write(file_data)
        
        try:
            # 创建OpenAI客户端（使用Kimi API）
            from openai import OpenAI
            
            client = OpenAI(
                api_key=KIMI_API_KEY,
                base_url=KIMI_BASE_URL,
            )
            
            # 上传文件
            try:
                from pathlib import Path
                file_object = client.files.create(
                    file=Path(temp_file_path),
                    purpose="file-extract"
                )
                logger.info(f"文件上传成功，文件ID: {file_object.id}")
                
                # 获取文件内容
                try:
                    file_content = client.files.content(file_id=file_object.id).text
                    logger.info("文件内容提取成功")
                except Exception as e:
                    logger.error(f"提取文件内容失败: {str(e)}")
                    return JsonResponse({'error': f'提取文件内容失败: {str(e)}'}, status=500)
                
                # 构建批改系统提示词
                analysis_system_prompt = """你是一个专业的教育助手，能够分析试题内容，提供详细的批改和改进建议。
请按照以下格式进行分析：
1. 题目内容：识别并列出试题的完整内容
2. 答案评析：分析学生的回答，指出正确之处和错误之处
3. 评分：给出一个合理的分数和评分依据
4. 改进建议：针对错误之处，提供具体且有教育意义的改进建议
5. 知识要点：列出与此题相关的关键知识点和学习资源"""
                
                # 构建推荐试题的系统提示词
                recommend_system_prompt = """你是一个专业的教育助手，能够根据学生的试题作答情况，推荐适合的同类型试题。
推荐的试题应当以下列格式呈现：
题目1：[题目内容]
参考答案：[标准答案]
难度：[简单/中等/困难]
知识点：[相关知识点]

题目2：[题目内容]
...

请确保推荐5道题目，难度应逐步提升，涵盖相同的知识点，但形式可以有所变化，以帮助学生从不同角度巩固知识。"""
                
                # 第一部分：试题批改与分析请求
                logger.info("发送试题批改分析请求到Kimi API")
                try:
                    # 构建分析消息
                    analysis_messages = [
                        {
                            "role": "system",
                            "content": "你是一个专业的教育助手，能够分析试题内容，提供详细的批改和改进建议。"
                        },
                        {
                            "role": "system",
                            "content": file_content  # 文件内容作为系统消息
                        },
                        {
                            "role": "system",
                            "content": analysis_system_prompt
                        },
                        {
                            "role": "user",
                            "content": prompt
                        }
                    ]
                    
                    # 调用Kimi API进行分析
                    analysis_completion = client.chat.completions.create(
                        model=KIMI_MODEL,
                        messages=analysis_messages,
                        temperature=0.3,
                    )
                    
                    # 获取分析结果
                    analysis_result = analysis_completion.choices[0].message.content
                    logger.info("试题批改分析完成")
                except Exception as e:
                    logger.error(f"分析试题失败: {str(e)}")
                    return JsonResponse({'error': f'分析试题失败: {str(e)}'}, status=500)
                
                # 第二部分：推荐试题请求
                logger.info("发送推荐试题请求到Kimi API")
                try:
                    # 构建推荐消息
                    recommend_messages = [
                        {
                            "role": "system",
                            "content": "你是一个专业的教育助手，能够根据学生的试题作答情况，推荐适合的同类型试题。"
                        },
                        {
                            "role": "system",
                            "content": file_content  # 文件内容作为系统消息
                        },
                        {
                            "role": "system",
                            "content": recommend_system_prompt
                        },
                        {
                            "role": "user",
                            "content": "请根据这份试题内容和答题情况，推荐5道类似难度和知识点的练习题，以标准试题格式呈现，包含题目描述和参考答案"
                        }
                    ]
                    
                    # 调用Kimi API进行推荐
                    recommend_completion = client.chat.completions.create(
                        model=KIMI_MODEL,
                        messages=recommend_messages,
                        temperature=0.7,  # 增加推荐试题的多样性
                    )
                    
                    # 获取推荐结果
                    recommendation = recommend_completion.choices[0].message.content
                    logger.info("推荐试题生成完成")
                except Exception as e:
                    logger.error(f"生成推荐试题失败: {str(e)}")
                    # 如果只有推荐部分失败，仍然返回分析结果
                    recommendation = f"生成推荐试题失败: {str(e)}"
                
                # 清理文件（可选）
                try:
                    client.files.delete(file_id=file_object.id)
                    logger.info(f"已删除Kimi服务器上的文件: {file_object.id}")
                except Exception as e:
                    logger.warning(f"删除Kimi服务器上的文件失败: {str(e)}")
                
            except Exception as e:
                logger.error(f"上传文件到Kimi API失败: {str(e)}")
                return JsonResponse({'error': f'上传文件到Kimi API失败: {str(e)}'}, status=500)
            
        except ImportError as e:
            logger.error(f"导入OpenAI模块失败: {str(e)}")
            return JsonResponse({'error': '服务器缺少必要的库: openai'}, status=500)
        
        # 准备下载链接
        analysis_download_url = None
        recommend_download_url = None
        
        if download_result:
            # 保存分析结果
            analysis_filename = f"kimi_analysis_{int(time.time())}.txt"
            analysis_download_url = save_text_to_file(analysis_result, analysis_filename)
            
            # 保存推荐试题
            recommend_filename = f"kimi_recommended_exercises_{int(time.time())}.txt"
            recommend_download_url = save_text_to_file(recommendation, recommend_filename)
        
        # 清理临时文件
        try:
            os.remove(temp_file_path)
        except Exception as e:
            logger.warning(f"删除临时文件失败: {str(e)}")
        
        # 返回结果
        return JsonResponse({
            'analysis': analysis_result,
            'recommendation': recommendation,
            'analysis_download_url': analysis_download_url,
            'recommend_download_url': recommend_download_url,
            'processing_method': 'kimi'
        })
        
    except Exception as e:
        logger.error(f"使用Kimi API分析时发生错误: {str(e)}")
        return JsonResponse({'error': f'处理失败: {str(e)}'}, status=500)

def convert_word_to_images(file_data, file_name):
    """
    将Word文档转换为一系列图片，用于后续OCR处理
    
    参数:
        file_data: Word文件的字节数据
        file_name: 文件名
        
    返回:
        list: 生成的图片路径列表
    """
    import os
    import tempfile
    import uuid
    from pdf2image import convert_from_path
    import subprocess
    
    temp_dir = TEMP_DIR
    os.makedirs(temp_dir, exist_ok=True)
    
    # 创建唯一标识符，避免文件名冲突
    unique_id = str(uuid.uuid4())
    temp_word_path = os.path.join(temp_dir, f"temp_word_{unique_id}{os.path.splitext(file_name)[1]}")
    
    try:
        # 保存Word文件到临时位置
        with open(temp_word_path, 'wb') as f:
            f.write(file_data)
        
        # 转换为PDF
        pdf_path = os.path.join(temp_dir, f"temp_pdf_{unique_id}.pdf")
        conversion_success = False
        
        # 使用libreoffice转换
        try:
            libreoffice_cmd = ['libreoffice', '--headless', '--convert-to', 'pdf', '--outdir', temp_dir, temp_word_path]
            subprocess.run(libreoffice_cmd, check=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            
            # 获取生成的PDF文件名（libreoffice会保留原始文件名但更改扩展名）
            pdf_filename = os.path.splitext(os.path.basename(temp_word_path))[0] + ".pdf"
            pdf_path = os.path.join(temp_dir, pdf_filename)
            
            if os.path.exists(pdf_path):
                conversion_success = True
                logger.info(f"使用libreoffice成功将Word转换为PDF: {pdf_path}")
        except (subprocess.SubprocessError, FileNotFoundError) as e:
            logger.warning(f"libreoffice转换Word到PDF失败: {str(e)}")
            
        # 如果libreoffice转换失败，尝试使用unoconv
        if not conversion_success:
            try:
                unoconv_cmd = ['unoconv', '-f', 'pdf', '-o', pdf_path, temp_word_path]
                subprocess.run(unoconv_cmd, check=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                
                if os.path.exists(pdf_path):
                    conversion_success = True
                    logger.info(f"使用unoconv成功将Word转换为PDF: {pdf_path}")
            except (subprocess.SubprocessError, FileNotFoundError) as e:
                logger.warning(f"unoconv转换Word到PDF失败: {str(e)}")
        
        # 如果上述方法都失败，返回空列表
        if not conversion_success:
            logger.error("无法将Word转换为PDF，无法继续处理")
            return []
        
        # 将PDF转换为图像
        image_paths = []
        images = convert_from_path(
            pdf_path, 
            dpi=300,  # 较高的DPI以获得更好的OCR结果
            output_folder=temp_dir,
            fmt='png',
            paths_only=True
        )
        
        for i, img_path in enumerate(images):
            # 重命名为更有意义的名称
            new_img_path = os.path.join(temp_dir, f"word_page_{unique_id}_{i+1}.png")
            os.rename(img_path, new_img_path)
            image_paths.append(new_img_path)
        
        logger.info(f"成功将Word文档转换为{len(image_paths)}张图片")
        return image_paths
    
    except Exception as e:
        logger.error(f"Word转图片过程失败: {str(e)}")
        return []
    finally:
        # 清理临时文件
        try:
            if os.path.exists(temp_word_path):
                os.remove(temp_word_path)
            
            # PDF文件可能有不同的路径，所以要检查
            pdf_files = [f for f in os.listdir(temp_dir) if f.startswith(f"temp_pdf_{unique_id}")]
            for pdf_file in pdf_files:
                os.remove(os.path.join(temp_dir, pdf_file))
        except Exception as e:
            logger.warning(f"清理临时文件失败: {str(e)}")

def image_based_document_ocr(file_data, file_name):
    """
    基于图像的文档OCR处理，适用于文本提取失败的Word和PDF文档
    
    步骤:
    1. 将文档转换为高质量图像
    2. 使用OCR服务提取文本
    3. 对提取的文本进行后处理
    
    参数:
        file_data: 文件二进制数据
        file_name: 文件名
        
    返回:
        str: 提取的文本内容
    """
    import os
    import time
    import uuid
    from PIL import Image, ImageOps, ImageEnhance
    import io
    import base64
    import requests
    
    # 获取文件扩展名
    file_extension = os.path.splitext(file_name)[1].lower()
    
    # 创建临时目录
    temp_dir = TEMP_DIR
    os.makedirs(temp_dir, exist_ok=True)
    
    # 生成唯一标识符
    unique_id = str(uuid.uuid4())
    
    # 保存原始文件
    temp_file_path = os.path.join(temp_dir, f"temp_doc_{unique_id}{file_extension}")
    with open(temp_file_path, "wb") as f:
        f.write(file_data)
    
    try:
        image_paths = []
        
        # 根据文件类型选择处理方法
        if file_extension in ['.doc', '.docx']:
            # Word文档转图像
            image_paths = convert_word_to_images(file_data, file_name)
        elif file_extension == '.pdf':
            # PDF转图像
            from pdf2image import convert_from_path
            
            try:
                images = convert_from_path(
                    temp_file_path, 
                    dpi=300,  # 高DPI
                    output_folder=temp_dir,
                    fmt='png',
                    paths_only=True
                )
                
                for i, img_path in enumerate(images):
                    # 重命名
                    new_img_path = os.path.join(temp_dir, f"pdf_page_{unique_id}_{i+1}.png")
                    os.rename(img_path, new_img_path)
                    image_paths.append(new_img_path)
                
                logger.info(f"成功将PDF转换为{len(image_paths)}张图片")
            except Exception as e:
                logger.error(f"PDF转图片失败: {str(e)}")
                return f"无法从PDF提取内容: {str(e)}"
        
        if not image_paths:
            return "无法将文档转换为图片进行处理"
        
        # 处理转换后的图片以提高OCR质量
        enhanced_image_paths = []
        for img_path in image_paths:
            try:
                # 打开图片
                img = Image.open(img_path)
                
                # 转换为灰度（提高OCR准确率）
                gray_img = ImageOps.grayscale(img)
                
                # 提高对比度（使文本更清晰）
                enhancer = ImageEnhance.Contrast(gray_img)
                enhanced_img = enhancer.enhance(1.5)  # 提高50%的对比度
                
                # 保存增强后的图片
                enhanced_path = img_path.replace('.png', '_enhanced.png')
                enhanced_img.save(enhanced_path, 'PNG')
                enhanced_image_paths.append(enhanced_path)
                
                logger.info(f"成功增强图片质量: {enhanced_path}")
            except Exception as e:
                logger.warning(f"图片增强失败: {str(e)}，使用原始图片")
                enhanced_image_paths.append(img_path)
        
        # 使用OCR服务提取文本
        all_ocr_texts = []
        
        # 优先使用百度OCR（如果配置了）
        if BAIDU_API_KEY and BAIDU_SECRET_KEY:
            logger.info("使用百度OCR服务提取文本")
            
            try:
                # 获取百度OCR访问令牌
                token_url = f"https://aip.baidubce.com/oauth/2.0/token?grant_type=client_credentials&client_id={BAIDU_API_KEY}&client_secret={BAIDU_SECRET_KEY}"
                response = requests.get(token_url)
                access_token = response.json()['access_token']
                
                for img_path in enhanced_image_paths:
                    with open(img_path, 'rb') as f:
                        img_data = f.read()
                    
                    img_base64 = base64.b64encode(img_data).decode('utf-8')
                    
                    # 调用通用文字识别高精度版API
                    ocr_url = f"https://aip.baidubce.com/rest/2.0/ocr/v1/accurate_basic?access_token={access_token}"
                    headers = {'Content-Type': 'application/x-www-form-urlencoded'}
                    data = {'image': img_base64, 'detect_direction': 'true', 'paragraph': 'true'}
                    
                    ocr_response = requests.post(ocr_url, headers=headers, data=data)
                    result = ocr_response.json()
                    
                    if 'words_result' in result:
                        page_text = "\n".join([item['words'] for item in result['words_result']])
                        all_ocr_texts.append(page_text)
                        logger.info(f"百度OCR成功提取文本，长度: {len(page_text)}")
            except Exception as e:
                logger.error(f"百度OCR处理失败: {str(e)}")
        
        # 如果百度OCR失败或未配置，尝试使用Python内置的Tesseract OCR
        if not all_ocr_texts:
            try:
                import pytesseract
                
                for img_path in enhanced_image_paths:
                    img = Image.open(img_path)
                    
                    # 使用Tesseract OCR
                    text = pytesseract.image_to_string(img, lang='chi_sim+eng')
                    
                    if text.strip():
                        all_ocr_texts.append(text)
                        logger.info(f"Tesseract OCR成功提取文本，长度: {len(text)}")
            except (ImportError, Exception) as e:
                logger.error(f"Tesseract OCR处理失败: {str(e)}")
        
        # 如果两种OCR方法都失败，返回错误信息
        if not all_ocr_texts:
            return "OCR提取文本失败，请提供更清晰的文档或尝试将文档转换为纯文本格式"
        
        # 合并OCR结果
        combined_text = "\n\n".join(all_ocr_texts)
        
        # 后处理OCR文本
        processed_text = clean_ocr_text(combined_text)
        
        # 移除临时文件
        try:
            os.remove(temp_file_path)
            for img_path in image_paths + enhanced_image_paths:
                if os.path.exists(img_path):
                    os.remove(img_path)
        except Exception as e:
            logger.warning(f"清理临时文件失败: {str(e)}")
        
        return processed_text
    
    except Exception as e:
        logger.error(f"基于图像的文档OCR处理失败: {str(e)}")
        return f"处理文档失败: {str(e)}"

def clean_ocr_text(text):
    """
    清理OCR识别后的文本
    
    参数:
        text: OCR识别的原始文本
        
    返回:
        str: 清理后的文本
    """
    import re
    
    # 删除多余的换行
    text = re.sub(r'\n{3,}', '\n\n', text)
    
    # 删除可能的水印或页眉页脚
    lines = text.split('\n')
    filtered_lines = []
    
    for line in lines:
        # 跳过可能的页码
        if re.match(r'^\s*\d+\s*$', line):
            continue
        
        # 跳过短的、可能是水印或噪声的行
        if len(line.strip()) < 3:
            continue
        
        # 跳过重复出现的相同行（如页眉页脚）
        if filtered_lines and line.strip() in [l.strip() for l in filtered_lines[-3:]]:
            continue
        
        filtered_lines.append(line)
    
    # 重新组合文本
    text = '\n'.join(filtered_lines)
    
    # 格式化常见问题格式
    # 标题行（通常是居中、单独一行的文本）
    text = re.sub(r'^([^\n]{5,50})$', r'\n\1\n', text, flags=re.MULTILINE)
    
    # 题号和问题（如 "1. 问题内容"）
    text = re.sub(r'(\d+[\.:、])([^\n])', r'\n\1 \2', text)
    
    # 选项（如 "A. 选项内容"）
    text = re.sub(r'([A-D][\.:、])([^\n])', r'\n\1 \2', text)
    
    # 删除非打印字符和控制字符
    text = re.sub(r'[\x00-\x1F\x7F-\x9F]', '', text)
    
    # 规范化空白字符
    text = re.sub(r'\s+', ' ', text)
    text = re.sub(r' *\n *', '\n', text)
    
    return text.strip()

@csrf_exempt
def analysis(request):
    """处理分析请求"""
    if request.method != 'POST':
        return JsonResponse({'error': '只接受POST请求'}, status=405)
    
    # 检查文件是否上传
    if 'file' not in request.FILES:
        return JsonResponse({'error': '没有上传文件'}, status=400)
    
    file = request.FILES['file']
    prompt = request.POST.get('prompt', '分析我给你的试题,进行批改并给学生提出改进建议')
    model = request.POST.get('model', 'deepseek-v3')  # 获取用户选择的文本模型
    vision_model = request.POST.get('vision_model', 'qwen-vl-plus')  # 获取用户选择的视觉模型
    processing_method = request.POST.get('processing_method', 'ocr')  # 获取图片处理方法，默认为OCR
    use_web_search = request.POST.get('use_web_search', 'false').lower() == 'true'  # 是否使用网络搜索
    download_result = request.POST.get('download_result', 'false').lower() == 'true'  # 是否下载结果
    
    # 强制将"ocr"和"online_ocr"都转为"ocr"
    if processing_method in ['ocr', 'online_ocr']:
        processing_method = 'ocr'
    
    # 获取选择的模型配置
    text_model_config = get_text_model(model)
    text_model_id = text_model_config["model_id"]
    
    # 设置API请求头
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json"
    }
    
    logger.info(f"使用文本模型: {text_model_id}, 视觉模型: {vision_model}, 处理方法: {processing_method}, 网络搜索: {use_web_search}")
    
    try:
        # 处理vision模式（视觉分析）
        if processing_method == 'vision' and file.name.lower().endswith(('.jpg', '.jpeg', '.png', '.gif')):
            try:
                # 读取图像数据
                file.seek(0)
                image_data = file.read()
                
                # 使用视觉模型处理图像进行分析
                analysis_result = extract_text_with_vision_model(image_data, prompt=prompt, task_type="analysis", model_key=vision_model)
                
                # 使用相同的视觉模型获取推荐习题
                recommendation = extract_text_with_vision_model(image_data, prompt=prompt, task_type="recommend", model_key=vision_model)
                
                # 处理下载请求
                analysis_download_url = None
                recommend_download_url = None
                
                if download_result:
                    # 保存分析结果
                    analysis_filename = f"vision_analysis_result_{int(time.time())}.txt"
                    analysis_download_url = save_text_to_file(analysis_result, analysis_filename)
                    
                    # 保存推荐结果
                    recommend_filename = f"vision_recommend_result_{int(time.time())}.txt"
                    recommend_download_url = save_text_to_file(recommendation, recommend_filename)
                
                # 返回结果
                response_data = {
                    'analysis': analysis_result,
                    'recommendation': recommendation,
                    'processing_method': 'vision'
                }
                
                if download_result:
                    response_data['analysis_download_url'] = analysis_download_url
                    response_data['recommend_download_url'] = recommend_download_url
                
                return JsonResponse(response_data)
            except Exception as e:
                logger.error(f"处理视觉模式请求失败: {str(e)}")
                return JsonResponse({'error': f'处理视觉模式请求失败: {str(e)}'}, status=500)
        
        # 处理文本模式（OCR或文本提取）
        try:
            # 读取文件数据
            file.seek(0)
            file_data = file.read()
            
            # 使用最佳方法提取文本
            extracted_text = extract_text_from_file(file_data, file.name)
            
            # 检查结果是否为有效文本
            if not extracted_text:
                return JsonResponse({'error': '无法从文件中提取文本'}, status=400)
            
            # 检查是否是错误消息（以特定错误前缀开头）
            error_prefixes = ["处理失败", "无法处理", "无法从", "不支持的"]
            for prefix in error_prefixes:
                if isinstance(extracted_text, str) and extracted_text.startswith(prefix):
                    return JsonResponse({'error': extracted_text}, status=400)
            
            # 清理和预处理提取的文本
            processed_text = preprocess_extracted_text(extracted_text)
            logger.info(f"成功提取并预处理文本，长度: {len(processed_text)}")
            
            # 分析系统提示词
            system_prompt = """你是一个专业的教育助手，能够分析试题内容，提供详细的批改和改进建议。
请按照以下格式进行分析：
1. 题目内容：识别并列出试题的完整内容
2. 答案评析：分析学生的回答，指出正确之处和错误之处
3. 评分：给出一个合理的分数和评分依据
4. 改进建议：针对错误之处，提供具体且有教育意义的改进建议
5. 知识要点：列出与此题相关的关键知识点和学习资源"""
            
            # 准备消息内容
            analysis_messages = [
                {
                    "role": "system",
                    "content": system_prompt
                },
                {
                    "role": "user",
                    "content": f"{prompt}\n\n{processed_text}"
                }
            ]
            
            # 调用API进行分析
            max_retries = 3
            retry_count = 0
            full_analysis = ""
            
            while retry_count < max_retries and not full_analysis:
                try:
                    response = requests.post(
                        SILICON_FLOW_API_URL,
                        headers=headers,
                        json={
                            "model": text_model_id,
                            "messages": analysis_messages,
                            "temperature": 0.7,
                            "max_tokens": 4000,
                            "stream": False
                        },
                        timeout=120
                    )
                    
                    if response.status_code == 200:
                        analysis_data = response.json()
                        full_analysis = analysis_data['choices'][0]['message']['content']
                    else:
                        logger.error(f"API调用失败: {response.status_code}, {response.text}")
                        retry_count += 1
                        time.sleep(3)
                except Exception as e:
                    logger.error(f"API请求异常: {str(e)}")
                    retry_count += 1
                    time.sleep(3)
            
            if not full_analysis:
                return JsonResponse({'error': 'API调用失败，请稍后再试'}, status=500)
            
            # 准备推荐试题
            recommend_system_prompt = """你是一个专业的教育助手，能够根据学生的试题作答情况，推荐适合的同类型试题。
推荐的试题应当以下列格式呈现：
题目1：[题目内容]
参考答案：[标准答案]
难度：[简单/中等/困难]
知识点：[相关知识点]

题目2：[题目内容]
...

请确保推荐3-5道题目，难度应逐步提升，涵盖相同的知识点，但形式可以有所变化，以帮助学生从不同角度巩固知识。"""
            
            recommend_messages = [
                {
                    "role": "system",
                    "content": recommend_system_prompt
                },
                {
                    "role": "user",
                    "content": f"请根据以下试题内容和答题情况，推荐类似难度和知识点的练习题：\n\n{processed_text}"
                }
            ]
            
            # 获取推荐试题
            retry_count = 0
            recommendation = ""
            
            while retry_count < max_retries and not recommendation:
                try:
                    response = requests.post(
                        SILICON_FLOW_API_URL,
                        headers=headers,
                        json={
                            "model": text_model_id,
                            "messages": recommend_messages,
                            "temperature": 0.8,
                            "max_tokens": 3000,
                            "stream": False
                        },
                        timeout=120
                    )
                    
                    if response.status_code == 200:
                        recommend_data = response.json()
                        recommendation = recommend_data['choices'][0]['message']['content']
                    else:
                        logger.error(f"推荐试题请求失败: {response.status_code}, {response.text}")
                        retry_count += 1
                        time.sleep(3)
                except Exception as e:
                    logger.error(f"推荐试题请求异常: {str(e)}")
                    retry_count += 1
                    time.sleep(3)
            
            if not recommendation:
                recommendation = "生成推荐试题失败，请稍后再试。"
            
            # 处理下载请求
            analysis_download_url = None
            recommend_download_url = None
            
            if download_result:
                # 保存分析结果
                analysis_filename = f"analysis_result_{int(time.time())}.txt"
                analysis_download_url = save_text_to_file(full_analysis, analysis_filename)
                
                # 保存推荐试题
                recommend_filename = f"recommended_exercises_{int(time.time())}.txt"
                recommend_download_url = save_text_to_file(recommendation, recommend_filename)
            
            # 返回结果
            return JsonResponse({
                'extracted_text': processed_text,  # 方便调试
                'analysis': full_analysis,
                'recommendation': recommendation,
                'analysis_download_url': analysis_download_url,
                'recommend_download_url': recommend_download_url,
                'processing_method': processing_method
            })
            
        except Exception as e:
            logger.error(f"处理请求失败: {str(e)}")
            return JsonResponse({'error': f'处理请求失败: {str(e)}'}, status=500)
    
    except Exception as e:
        logger.error(f"处理请求失败: {str(e)}")
        return JsonResponse({'error': f'处理请求失败: {str(e)}'}, status=500)

@csrf_exempt
def recommend(request):
    """处理推荐试题请求"""
    if request.method != 'POST':
        return JsonResponse({'error': '只接受POST请求'}, status=405)
    
    prompt = request.POST.get('prompt', '')
    model = request.POST.get('model', 'deepseek-v3')  # 获取用户选择的文本模型
    vision_model = request.POST.get('vision_model', 'qwen-vl-plus')  # 获取用户选择的视觉模型
    processing_method = request.POST.get('processing_method', 'vision')  # 默认使用视觉模型
    download_result = request.POST.get('download_result', 'false').lower() == 'true'  # 是否下载结果
    
    # 获取选择的模型配置
    text_model_config = get_text_model(model)
    text_model_id = text_model_config["model_id"]
    
    logger.info(f"推荐功能 - 使用文本模型: {text_model_id}, 视觉模型: {vision_model}, 处理方法: {processing_method}")
    
    try:
        # 检查是否有文件上传（用于视觉模型处理）
        if 'file' in request.FILES:
            file = request.FILES['file']
            
            # 根据文件类型选择合适的处理方法
            file_extension = os.path.splitext(file.name)[1].lower()
            
            # 如果是图像文件并选择了视觉模型处理
            if file_extension in ['.jpg', '.jpeg', '.png', '.bmp', '.tiff', '.webp', '.gif'] and processing_method == 'vision':
                # 如果选择了火山引擎的豆包模型
                if vision_model and vision_model.startswith('doubao'):
                    logger.info(f"推荐功能 - 使用火山引擎视觉模型: {vision_model} 处理图像")
                    
                    # 读取图像数据
                    file.seek(0)
                    image_data = file.read()
                    
                    # 使用火山引擎视觉模型生成推荐试题
                    recommendation = extract_text_with_volc_vision_model(
                        image_data, 
                        prompt, 
                        task_type="recommend", 
                        model_key=vision_model
                    )
                    
                    # 如果需要下载结果
                    download_url = None
                    if download_result:
                        # 保存推荐试题
                        filename = f"volc_recommended_exercises_{int(time.time())}.txt"
                        file_path = os.path.join(RESULT_DIR, filename)
                        with open(file_path, 'w', encoding='utf-8') as f:
                            f.write(recommendation)
                        download_url = f"/media/ocr_results/{filename}"
                    
                    return JsonResponse({
                        'recommendation': recommendation,
                        'download_url': download_url, 
                        'processing_method': 'vision'
                    })
                
                # 使用硅基流动API的视觉模型
                # 读取图像并转换为Base64
                file.seek(0)
                image_data = file.read()
                
                # 使用视觉模型处理图像
                recommendation = extract_text_with_vision_model(
                    image_data, 
                    prompt, 
                    task_type="recommend", 
                    model_key=vision_model
                )
                
                # 如果需要下载结果
                download_url = None
                if download_result:
                    # 保存推荐试题
                    filename = f"recommended_exercises_{int(time.time())}.txt"
                    file_path = os.path.join(RESULT_DIR, filename)
                    with open(file_path, 'w', encoding='utf-8') as f:
                        f.write(recommendation)
                    download_url = f"/media/ocr_results/{filename}"
                
                return JsonResponse({
                    'recommendation': recommendation,
                    'download_url': download_url,
                    'processing_method': 'vision'
                })
            
            # 非图像文件或选择了OCR模式
            # 读取文件数据
            file.seek(0)
            file_data = file.read()
            
            # 使用OCR提取文本
            extracted_text = extract_text_from_file(file_data, file.name)
            
            # 生成推荐试题
            system_prompt = """你是一个专业的教育助手，能够根据学生的试题作答情况，推荐适合的同类型试题。
推荐的试题应当以下列格式呈现：
题目1：[题目内容]
参考答案：[标准答案]
难度：[简单/中等/困难]
知识点：[相关知识点]

题目2：[题目内容]
...

请确保推荐5道题目，难度应逐步提升，涵盖相同的知识点，但形式可以有所变化，以帮助学生从不同角度巩固知识。"""
            
            # 调用文本模型生成推荐试题
            headers = {
                "Authorization": f"Bearer {API_KEY}",
                "Content-Type": "application/json"
            }
            
            response = requests.post(
                SILICON_FLOW_API_URL,
                headers=headers,
                json={
                    "model": text_model_id,
                    "messages": [
                        {
                            "role": "system",
                            "content": system_prompt
                        },
                        {
                            "role": "user",
                            "content": f"请根据以下试题内容，推荐类似难度和知识点的练习题：\n\n{extracted_text}"
                        }
                    ],
                    "temperature": 0.7,
                    "max_tokens": 3000
                },
                timeout=60
            )
            
            if response.status_code == 200:
                recommendation = response.json()['choices'][0]['message']['content']
                
                # 如果需要下载结果
                download_url = None
                if download_result:
                    # 保存推荐试题
                    filename = f"recommended_exercises_{int(time.time())}.txt"
                    download_url = save_text_to_file(recommendation, filename)
                
                return JsonResponse({
                    'recommendation': recommendation,
                    'download_url': download_url,
                    'processing_method': 'text'
                })
            else:
                return JsonResponse({'error': f'API调用失败: {response.text}'}, status=500)
        
        # 如果没有文件上传，只有文本提示词
        if not prompt:
            return JsonResponse({'error': '请提供试题内容或上传试题文件'}, status=400)
        
        # 使用文本提示词生成推荐试题
        system_prompt = """你是一个专业的教育助手，能够根据试题描述，推荐适合的同类型试题。
推荐的试题应当以下列格式呈现：
题目1：[题目内容]
参考答案：[标准答案]
难度：[简单/中等/困难]
知识点：[相关知识点]

题目2：[题目内容]
...

请确保推荐5道题目，难度应逐步提升，涵盖相同的知识点，但形式可以有所变化，以帮助学生从不同角度巩固知识。"""
        
        # 调用文本模型
        headers = {
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json"
        }
        
        response = requests.post(
            SILICON_FLOW_API_URL,
            headers=headers,
            json={
                "model": text_model_id,
                "messages": [
                    {
                        "role": "system",
                        "content": system_prompt
                    },
                    {
                        "role": "user",
                        "content": prompt
                    }
                ],
                "temperature": 0.7,
                "max_tokens": 3000
            },
            timeout=60
        )
        
        if response.status_code == 200:
            recommendation = response.json()['choices'][0]['message']['content']
            
            # 如果需要下载结果
            download_url = None
            if download_result:
                # 保存推荐试题
                filename = f"recommended_exercises_{int(time.time())}.txt"
                download_url = save_text_to_file(recommendation, filename)
            
            return JsonResponse({
                'recommendation': recommendation,
                'download_url': download_url,
                'processing_method': 'text'
            })
        else:
            return JsonResponse({'error': f'API调用失败: {response.text}'}, status=500)
            
    except Exception as e:
        logger.error(f"处理推荐请求失败: {str(e)}")
        return JsonResponse({'error': f'处理推荐请求失败: {str(e)}'}, status=500)

# 百度千帆相关函数
# 千帆API锁，用于控制并发
qianfan_api_lock = threading.Lock()
# 不再需要缓存千帆API访问令牌和过期时间
# qianfan_access_token = None
# qianfan_token_expires = 0

def process_file_with_qianfan_multimodal(file_data, file_name, prompt="分析这份内容，识别内容，评分并给出详细批改意见和改进建议"):
    """使用百度千帆多模态API处理文件，提取内容并分析"""
    temp_file_path = None
    
    try:
        # 确保file_data是字节数据
        try:
            file_data = ensure_bytes(file_data)
        except Exception as e:
            logger.error(f"读取文件内容失败: {str(e)}")
            return f"读取文件内容失败: {str(e)}"
        
        # 创建临时文件路径和保存文件    
        try:
            # 为避免文件名冲突，添加时间戳
            timestamp = int(time.time())
            safe_filename = f"{timestamp}_{file_name.replace(' ', '_')}"
            
            # 创建临时文件
            temp_file_path = os.path.join(TEMP_DIR, safe_filename)
            
            # 确保临时目录存在
            os.makedirs(TEMP_DIR, exist_ok=True)
            
            # 保存文件到临时路径
            with open(temp_file_path, "wb") as f:
                f.write(file_data)
        except (IOError, OSError) as e:
            logger.error(f"保存临时文件失败: {str(e)}")
            return f"保存临时文件失败: {str(e)}"
        
        # 检查文件类型
        file_extension = os.path.splitext(file_name)[1].lower()
        is_image = file_extension in ['.jpg', '.jpeg', '.png', '.bmp', '.gif']
        logger.info(f"处理文件: {file_name}, 扩展名: {file_extension}, 图像文件: {is_image}")
        
        # 获取文件内容
        if is_image:
            # 如果是图片文件，使用图片+文本格式
            file_content = None
            # 准备图片内容（转换为base64编码）
            logger.info("转换图像为base64编码")
            try:
                image_base64 = base64.b64encode(file_data).decode('utf-8')
            except Exception as e:
                logger.error(f"转换图像为base64失败: {str(e)}")
                return f"处理图像失败: {str(e)}"
        else:
            # 提取文件内容
            try:
                # 确保使用正确的参数调用函数
                logger.info(f"从 {file_extension} 文件提取文本内容")
                file_content = extract_text_from_file(file_data, file_name)
                if not file_content:
                    logger.warning(f"无法从文件中提取内容: {file_name}")
                    return "无法从文件中提取内容，请检查文件格式或尝试其他文件。"
            except Exception as e:
                logger.error(f"从文件提取文本失败: {str(e)}")
                return f"从文件提取文本失败: {str(e)}"
        
        # 构建API请求头 - 使用新的认证方式
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {QIANFAN_API_KEY}"
        }
        
        logger.info(f"准备调用千帆API，模型: {QIANFAN_MODEL}, 使用直接Bearer认证")
        
        # 构建系统提示，引导模型生成结构化输出
        system_prompt = """您是一位经验丰富的教育助手，专长于分析教育内容并提供相关推荐。
请遵循以下格式回复：

【分析部分】
1. 试题内容: (识别并总结试题内容)
2. 评分分析: (分析解答质量，给出合理评分)
3. 优点: (指出解答的优点)
4. 改进建议: (指出需要改进的地方)
5. 知识要点: (总结相关知识点)

【推荐习题部分】
根据分析结果，推荐5道与主题相关的练习题，格式如下:
题目1: (题目内容)
参考答案: (答案)
难度: (简单/中等/困难)

题目2: (题目内容)
...以此类推，共5道题。

务必清晰区分【分析部分】和【推荐习题部分】，确保输出格式规范。"""

        # 准备消息内容
        if is_image:
            # 构建图片+文本消息
            messages = [
                {
                    "role": "system",
                    "content": system_prompt
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": prompt
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{image_base64}"
                            }
                        }
                    ]
                }
            ]
        else:
            # 构建纯文本消息
            messages = [
                {
                    "role": "system",
                    "content": system_prompt
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": f"{prompt}：\n\n{file_content}"
                        }
                    ]
                }
            ]
        
        # 准备请求数据
        payload = {
            "model": QIANFAN_MODEL,
            "messages": messages,
            "temperature": 0.7,
            "stream": False
        }
        
        # 发送请求
        try:
            # 记录发送的请求信息（去除敏感信息）
            safe_payload = payload.copy()
            if is_image and 'messages' in safe_payload and len(safe_payload['messages']) > 0:
                # 如果包含图像，不记录图像内容
                for msg in safe_payload['messages']:
                    if 'content' in msg:
                        for content_item in msg['content']:
                            if content_item.get('type') == 'image_url':
                                content_item['image_url'] = {'url': '[图像数据已省略]'}
            
            logger.info(f"千帆API请求参数: 模型={QIANFAN_MODEL}, 请求URL={QIANFAN_API_URL}")
            logger.info(f"请求头部: {headers}")
            logger.info(f"精简后的请求内容: {json.dumps(safe_payload, ensure_ascii=False)[:300]}...")
            
            response = requests.post(
                QIANFAN_API_URL,
                headers=headers,
                json=payload,
                timeout=60  # 设置超时时间
            )
            
            # 记录原始响应信息
            logger.info(f"千帆API响应状态码: {response.status_code}")
            logger.info(f"千帆API响应头: {response.headers}")
            
            # 检查响应状态
            if response.status_code == 200:
                try:
                    resp_data = response.json()
                    logger.info(f"千帆API响应JSON: {json.dumps(resp_data, ensure_ascii=False)[:500]}...")
                    
                    # 提取分析结果
                    if 'choices' in resp_data and len(resp_data['choices']) > 0:
                        choice = resp_data['choices'][0]
                        if 'message' in choice and 'content' in choice['message']:
                            analysis_result = choice['message']['content']
                            
                            # 尝试通过【分析部分】和【推荐习题部分】进行分割
                            if "【分析部分】" in analysis_result and "【推荐习题部分】" in analysis_result:
                                parts = analysis_result.split("【推荐习题部分】")
                                analysis = parts[0].replace("【分析部分】", "").strip()
                                recommendation = "【推荐习题部分】" + parts[1].strip()
                            # 尝试通过其他常见分隔方式分割
                            elif "推荐习题" in analysis_result:
                                parts = analysis_result.split("推荐习题")
                                analysis = parts[0].strip()
                                recommendation = "推荐习题" + parts[1].strip()
                            elif "推荐试题" in analysis_result:
                                parts = analysis_result.split("推荐试题")
                                analysis = parts[0].strip()
                                recommendation = "推荐试题" + parts[1].strip()
                            # 如果没有明确分隔，尝试根据格式推断
                            elif "题目1" in analysis_result:
                                # 查找"题目1"的位置
                                title_index = analysis_result.find("题目1")
                                if title_index > 0:
                                    analysis = analysis_result[:title_index].strip()
                                    recommendation = analysis_result[title_index:].strip()
                                else:
                                    # 如果未找到明确的分隔，则整个结果作为分析部分
                                    analysis = analysis_result
                                    # 自动生成一条提示信息作为推荐
                                    recommendation = "模型未生成推荐习题，请尝试再次提交或修改提示词。"
                            else:
                                # 如果未找到明确的分隔，则整个结果作为分析部分
                                analysis = analysis_result
                                # 自动生成一条提示信息作为推荐
                                recommendation = "模型未生成推荐习题，请尝试再次提交或修改提示词。"
                            
                            return {
                                "analysis": analysis,
                                "recommendation": recommendation
                            }
                        else:
                            logger.error(f"千帆API响应缺少message或content字段: {resp_data}")
                            return f"解析API响应失败: 响应格式不正确，缺少必要字段"
                    else:
                        logger.error(f"千帆API响应缺少choices字段: {resp_data}")
                        return f"解析API响应失败: 响应格式不正确，缺少choices字段"
                    
                except (KeyError, IndexError) as e:
                    logger.error(f"解析API响应失败: {str(e)}")
                    logger.error(f"原始响应内容: {response.text[:1000]}")
                    return f"解析API响应失败: {str(e)}"
                except json.JSONDecodeError as e:
                    logger.error(f"API响应不是有效的JSON: {str(e)}")
                    logger.error(f"原始响应内容: {response.text[:1000]}")
                    return f"API响应不是有效的JSON: {str(e)}"
            elif response.status_code == 401:
                logger.error(f"API认证失败 (401): {response.text}")
                return f"API认证失败: 请检查API密钥配置"
            elif response.status_code == 403:
                logger.error(f"API权限不足 (403): {response.text}")
                return f"API权限不足: 您的API密钥可能没有权限访问该模型"
            elif response.status_code == 404:
                logger.error(f"API资源不存在 (404): {response.text}")
                return f"API资源不存在: 请检查API URL和模型名称"
            elif response.status_code >= 500:
                logger.error(f"API服务器错误 ({response.status_code}): {response.text}")
                return f"API服务器错误: 请稍后再试"
            else:
                logger.error(f"API请求失败: {response.status_code}, {response.text}")
                return f"API请求失败: 状态码 {response.status_code}"
        except requests.exceptions.Timeout:
            logger.error("API请求超时")
            return "API请求超时，请稍后再试"
        except requests.exceptions.ConnectionError:
            logger.error("API连接错误")
            return "无法连接到API服务器，请检查网络连接"
        except requests.exceptions.RequestException as e:
            logger.error(f"API请求异常: {str(e)}")
            return f"API请求异常: {str(e)}"
        except Exception as e:
            logger.error(f"API请求过程中发生未知错误: {str(e)}")
            logger.error(f"异常详情: {traceback.format_exc()}")
            return f"API请求过程中发生未知错误: {str(e)}"
    
    except Exception as e:
        logger.error(f"处理文件失败: {str(e)}")
        return f"处理文件失败: {str(e)}"
    finally:
        # 清理临时文件
        if temp_file_path and os.path.exists(temp_file_path):
            try:
                os.remove(temp_file_path)
                logger.info(f"已删除临时文件: {temp_file_path}")
            except Exception as e:
                logger.warning(f"删除临时文件失败: {str(e)}")
                
@csrf_exempt
def analysis_with_qianfan_multimodal(request):
    """使用百度千帆多模态API处理文件分析请求"""
    if request.method != 'POST':
        return JsonResponse({'error': '只接受POST请求'}, status=405)
    
    # 检查文件是否上传
    if 'file' not in request.FILES:
        return JsonResponse({'error': '没有上传文件'}, status=400)
    
    file = request.FILES['file']
    prompt = request.POST.get('prompt', '分析这份内容，识别内容，评分并给出详细批改意见和改进建议')
    download_result = request.POST.get('download_result', 'false').lower() == 'true'  # 是否下载结果
    
    try:
        # 读取文件内容
        file_data = file.read()
        file_name = file.name
        
        # 使用千帆多模态API处理文件
        result = process_file_with_qianfan_multimodal(file_data, file_name, prompt)
        
        # 处理结果
        if isinstance(result, dict) and 'analysis' in result and 'recommendation' in result:
            # 提取分析和推荐部分
            analysis_result = result['analysis']
            recommendation = result['recommendation']
        else:
            # 处理错误情况或字符串结果
            if isinstance(result, str) and (result.startswith("处理失败") or result.startswith("API请求失败")):
                return JsonResponse({'error': result}, status=500)
            else:
                # 尝试分割结果
                try:
                    parts = result.split("推荐习题")
                    if len(parts) > 1:
                        analysis_result = parts[0].strip()
                        recommendation = "推荐习题" + parts[1].strip()
                    else:
                        analysis_result = result
                        recommendation = "未能生成推荐习题。"
                except:
                    analysis_result = str(result)
                    recommendation = "无法生成推荐习题。"
        
        # 准备下载链接
        analysis_download_url = None
        recommend_download_url = None
        
        if download_result:
            # 确保目录存在
            os.makedirs(RESULT_DIR, exist_ok=True)
            
            # 保存分析结果
            analysis_filename = f"qianfan_analysis_{int(time.time())}.txt"
            analysis_download_url = save_text_to_file(analysis_result, analysis_filename)
            
            # 保存推荐试题
            recommend_filename = f"qianfan_recommended_exercises_{int(time.time())}.txt"
            recommend_download_url = save_text_to_file(recommendation, recommend_filename)
        
        # 返回结果
        return JsonResponse({
            'analysis': analysis_result,
            'recommendation': recommendation,
            'analysis_download_url': analysis_download_url,
            'recommend_download_url': recommend_download_url,
            'processing_method': 'qianfan_multimodal'
        })
        
    except Exception as e:
        logger.error(f"使用千帆多模态API分析时发生错误: {str(e)}")
        return JsonResponse({'error': f'处理失败: {str(e)}'}, status=500)

def chat_page(request):
    """渲染聊天页面"""
    return render(request, 'core/chat.html')

@csrf_exempt
def chat_with_aliyun(request):
    """使用阿里云API处理文本聊天请求"""
    if request.method != 'POST':
        return JsonResponse({'error': '只接受POST请求'}, status=405)
    
    # 解析请求数据
    try:
        data = json.loads(request.body)
        message = data.get('message', '')
        session_id = data.get('session_id', None)
        
        if not message:
            return JsonResponse({'error': '消息不能为空'}, status=400)
        
        logger.info(f"处理文本聊天请求: {message[:50]}...")
        
        # 如果没有会话ID，创建一个新的
        if not session_id:
            session_id = str(uuid.uuid4())
        
        # 创建阿里云API请求
        headers = {
            "Authorization": f"Bearer {ALIYUN_API_KEY}",
            "Content-Type": "application/json"
        }
        
        # 获取适合的模型
        text_model_id = "qwen-plus"
        
        # 发送请求到阿里云API
        try:
            response = requests.post(
                ALIYUN_URL,
                headers=headers,
                json={
                    "model": text_model_id,
                    "messages": [
                        {
                            "role": "user",
                            "content": message
                        }
                    ],
                    "temperature": 0.7,
                    "max_tokens": 2000
                },
                timeout=90  # 增加超时时间到90秒
            )
            
            if response.status_code == 200:
                api_response = response.json()
                reply = api_response['choices'][0]['message']['content']
                
                return JsonResponse({
                    'reply': reply,
                    'session_id': session_id,
                    'success': True
                })
            else:
                logger.error(f"阿里云API调用失败: {response.status_code}, {response.text}")
                return JsonResponse({
                    'error': f'API调用失败: {response.status_code}',
                    'success': False
                }, status=500)
        except requests.exceptions.Timeout:
            logger.error("阿里云API调用超时，请稍后重试")
            return JsonResponse({
                'error': '服务请求超时，请稍后重试',
                'success': False
            }, status=504)  # 使用504 Gateway Timeout状态码
        except requests.exceptions.ConnectionError:
            logger.error("连接阿里云API时出错，请检查网络连接")
            return JsonResponse({
                'error': '连接服务出错，请检查网络',
                'success': False
            }, status=502)  # 使用502 Bad Gateway状态码
            
    except json.JSONDecodeError:
        return JsonResponse({'error': '无效的JSON格式'}, status=400)
    except Exception as e:
        logger.error(f"处理聊天请求失败: {str(e)}")
        return JsonResponse({'error': f'处理请求失败: {str(e)}'}, status=500)

@csrf_exempt
def image_chat_with_aliyun(request):
    """使用阿里云API处理图文聊天请求"""
    if request.method != 'POST':
        return JsonResponse({'error': '只接受POST请求'}, status=405)
    
    # 检查文件和消息是否上传
    if 'image' not in request.FILES:
        return JsonResponse({'error': '没有上传图片'}, status=400)
    
    message = request.POST.get('message', '')
    session_id = request.POST.get('session_id', None)
    
    try:
        # 读取图片数据
        image = request.FILES['image']
        image_data = image.read()
        
        # 记录请求信息
        logger.info(f"处理图文聊天请求: 图片大小={len(image_data)/1024:.1f}KB, 消息={message[:50]}...")
        
        # 如果没有会话ID，创建一个新的
        if not session_id:
            session_id = str(uuid.uuid4())
        
        # 将图像编码为base64
        base64_image = base64.b64encode(image_data).decode('utf-8')
        
        # 创建阿里云API请求
        headers = {
            "Authorization": f"Bearer {ALIYUN_API_KEY}",
            "Content-Type": "application/json"
        }
        
        # 获取适合的视觉模型
        vision_model_id = "qwen-vl-plus"
        
        # 发送请求到阿里云API
        try:
            response = requests.post(
                ALIYUN_URL,
                headers=headers,
                json={
                    "model": vision_model_id,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": message or "请分析这张图片"},
                                {
                                    "type": "image_url",
                                    "image_url": {
                                        "url": f"data:image/jpeg;base64,{base64_image}"
                                    }
                                }
                            ]
                        }
                    ],
                    "temperature": 0.7,
                    "max_tokens": 2000
                },
                timeout=90  # 增加超时时间到90秒
            )
            
            if response.status_code == 200:
                api_response = response.json()
                reply = api_response['choices'][0]['message']['content']
                
                return JsonResponse({
                    'reply': reply,
                    'session_id': session_id,
                    'success': True
                })
            else:
                logger.error(f"阿里云API调用失败: {response.status_code}, {response.text}")
                return JsonResponse({
                    'error': f'API调用失败: {response.status_code}',
                    'success': False
                }, status=500)
        except requests.exceptions.Timeout:
            logger.error("阿里云API图像处理调用超时，请稍后重试")
            return JsonResponse({
                'error': '服务请求超时，请稍后重试或减小图片大小',
                'success': False
            }, status=504)  # 使用504 Gateway Timeout状态码
        except requests.exceptions.ConnectionError:
            logger.error("连接阿里云API时出错，请检查网络连接")
            return JsonResponse({
                'error': '连接服务出错，请检查网络',
                'success': False
            }, status=502)  # 使用502 Bad Gateway状态码
    
    except Exception as e:
        logger.error(f"处理图文聊天请求失败: {str(e)}")
        return JsonResponse({'error': f'处理请求失败: {str(e)}'}, status=500)
