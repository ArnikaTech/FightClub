from django.db import models
from django.conf import settings

from django_jalali.db import models as jmodels
from apps.students.models import Student
from apps.clubs.models import Club


class Payment(models.Model):
    METHOD_CHOICES = [
        ('cash', 'نقدی'),
        ('card', 'کارت'),
        ('online', 'آنلاین'),
        ('other', 'سایر'),
    ]
    
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='payments', verbose_name='هنرجو')
    club = models.ForeignKey(
        Club, on_delete=models.PROTECT, null=True, blank=True,
        related_name='payments', verbose_name='شعبه',
    )
    amount = models.DecimalField('مبلغ (تومان)', max_digits=12, decimal_places=0)
    payment_date = jmodels.jDateField('تاریخ پرداخت')
    month = models.CharField('ماه متناظر', max_length=20)
    method = models.CharField('روش پرداخت', max_length=10, choices=METHOD_CHOICES, default='cash')
    description = models.TextField('توضیحات', blank=True, null=True)
    created_at = models.DateTimeField('تاریخ ثبت', auto_now_add=True)
    
    class Meta:
        verbose_name = 'دریافتی'
        verbose_name_plural = 'دریافتی‌ها'
        ordering = ['-payment_date']
    
    def __str__(self):
        return f"{self.student.user.get_full_name()} - {self.amount:,} تومان"


class Expense(models.Model):
    """هزینه - پرداختی"""
    CATEGORY_CHOICES = [
        ('rent', 'اجاره'),
        ('salary', 'حقوق'),
        ('equipment', 'تجهیزات'),
        ('utility', 'قبض'),
        ('other', 'متفرقه'),
    ]
    
    club = models.ForeignKey(Club, on_delete=models.PROTECT, related_name='expenses', verbose_name='باشگاه')
    title = models.CharField('عنوان', max_length=200)
    amount = models.DecimalField('مبلغ (تومان)', max_digits=12, decimal_places=0)
    expense_date = jmodels.jDateField('تاریخ پرداخت')
    category = models.CharField('دسته‌بندی', max_length=20, choices=CATEGORY_CHOICES, default='other')
    description = models.TextField('توضیحات', blank=True, null=True)
    created_at = models.DateTimeField('تاریخ ثبت', auto_now_add=True)
    
    class Meta:
        verbose_name = 'پرداختی'
        verbose_name_plural = 'پرداختی‌ها'
        ordering = ['-expense_date']
    
    def __str__(self):
        return f"{self.title} - {self.amount:,} تومان"


class FeeDue(models.Model):
    student = models.ForeignKey('students.Student', on_delete=models.CASCADE, related_name='fee_dues')
    month = models.CharField('ماه', max_length=7, help_text='مثلاً: 1405/05')
    amount = models.PositiveIntegerField('مبلغ (تومان)', default=0)
    is_paid = models.BooleanField('پرداخت شد؟', default=False)
    paid_at = jmodels.jDateField('تاریخ پرداخت', null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'سررسید شهریه'
        verbose_name_plural = 'سررسیدهای شهریه'
        unique_together = ['student', 'month']

    def __str__(self):
        return f"{self.student.user.get_full_name()} - {self.month}"


class PaymentTransaction(models.Model):
    STATUS = [
        ('pending', 'در انتظار'),
        ('success', 'موفق'),
        ('failed', 'ناموفق'),
    ]
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='transactions')
    amount = models.PositiveIntegerField('مبلغ')
    month = models.CharField('ماه', max_length=7)
    authority = models.CharField('شناسه ارجاع', max_length=100)
    ref_id = models.CharField('کد رهگیری', max_length=100, blank=True, null=True)
    status = models.CharField('وضعیت', max_length=10, choices=STATUS, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = jmodels.jDateField('تاریخ پرداخت', null=True, blank=True)
