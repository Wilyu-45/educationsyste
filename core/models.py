from django.db import models

class Question(models.Model):
    question_text = models.TextField()
    answer_text = models.TextField()
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.question_text[:50]  # 显示前50个字符 