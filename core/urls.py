from django.urls import path
from . import views

urlpatterns = [
    path('', views.index, name='index'),
    path('analysis', views.analysis, name='analysis'),
    path('recommend', views.recommend, name='recommend'),
    path('test_baidu_ocr', views.test_baidu_ocr, name='test_baidu_ocr'),
    path('kimi_analysis', views.analysis_with_kimi, name='kimi_analysis'),
    path('chat', views.chat_page, name='chat_page'),
    path('api/chat', views.chat_with_aliyun, name='chat_with_aliyun'),
    path('api/image_chat', views.image_chat_with_aliyun, name='image_chat_with_aliyun'),
    path('api/qianfan/', views.analysis_with_qianfan_multimodal, name='analysis_with_qianfan'),
] 