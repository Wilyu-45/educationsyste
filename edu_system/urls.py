from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.views.static import serve
from django.http import HttpResponse

# 自定义媒体文件处理视图，设置正确的Content-Disposition头
def serve_media_with_download(request, path, document_root=None):
    response = serve(request, path, document_root)
    file_extension = path.split('.')[-1].lower()
    
    # 设置Content-Type
    if file_extension in settings.MEDIA_TYPES:
        response['Content-Type'] = settings.MEDIA_TYPES[file_extension]
    
    # 获取文件名
    filename = path.split('/')[-1]
    
    # 设置Content-Disposition头，让浏览器下载而不是显示
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    
    # 确保正确的字符编码
    if file_extension == 'txt':
        response['Content-Type'] = 'text/plain; charset=utf-8'
    
    return response

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('core.urls')),
    # 自定义媒体文件处理
    path('media/<path:path>', serve_media_with_download, {'document_root': settings.MEDIA_ROOT}),
]

# 注释掉或替换原来的media URL配置
# if settings.DEBUG:
#     urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT) 