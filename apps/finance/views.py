import csv
from urllib.parse import urlencode

from django.http import HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.views.generic import ListView, TemplateView, View
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib import messages
from django.db import transaction
from django.db.models import F, Q, Sum

import jdatetime
from .models import Payment, Expense, FeeDue
from apps.students.models import Student, Enrollment, Shift
from apps.clubs.models import Club, OrganizationMembership
from apps.clubs.access import managed_clubs_for
from apps.finance.models import Payment


def managed_students_for(user):
    if user.is_super_manager:
        return Student.objects.all()
    clubs = managed_clubs_for(user)
    if not user.is_super_manager and not clubs.exists():
        return Student.objects.none()
    return Student.objects.filter(
        Q(club__in=clubs)
        | Q(
            club_memberships__club__in=clubs,
            club_memberships__is_active=True,
            club__organization_id=F('club_memberships__club__organization_id'),
        )
    ).distinct()


def club_for_financial_record(user, student):
    """Choose an accessible, stable branch for a student's new receipt."""
    if user.is_super_manager:
        return student.club
    clubs = managed_clubs_for(user)
    primary_club = clubs.filter(pk=student.club_id).first()
    if primary_club:
        return primary_club
    membership = student.club_memberships.filter(
        club__in=clubs,
        is_active=True,
        club__organization_id=student.club.organization_id,
    ).select_related('club').first()
    return membership.club if membership else student.club


def visible_payments_for(user):
    if user.is_super_manager:
        return Payment.objects.all()
    clubs = managed_clubs_for(user)
    if clubs.exists():
        return Payment.objects.filter(
            Q(club__in=clubs)
            | Q(club__isnull=True, student__in=managed_students_for(user))
        ).distinct()
    try:
        return Payment.objects.filter(student=user.student_profile)
    except Student.DoesNotExist:
        return Payment.objects.none()


def report_finance_querysets(request):
    """Return report querysets constrained to the user's allowed branches."""
    user = request.user
    clubs = managed_clubs_for(user).filter(is_active=True).order_by('name')
    payments = visible_payments_for(user)
    expenses = managed_expenses_for(user)
    try:
        requested_club_id = int(request.GET.get('club', ''))
    except (TypeError, ValueError):
        requested_club_id = None
    selected_club = clubs.filter(pk=requested_club_id).first() if requested_club_id else None
    if selected_club:
        payments = payments.filter(
            Q(club=selected_club)
            | Q(club__isnull=True, student__club=selected_club)
        )
        expenses = expenses.filter(club=selected_club)
    return payments, expenses, clubs, selected_club


def managed_expenses_for(user):
    if user.is_super_manager:
        return Expense.objects.all()
    if managed_clubs_for(user).exists():
        return Expense.objects.filter(club__in=managed_clubs_for(user)).distinct()
    return Expense.objects.none()


def can_manage_finance(user):
    """Full financial ledger/report access is for platform and organization admins."""
    if not user.is_authenticated:
        return False
    if user.is_super_manager:
        return True
    return OrganizationMembership.objects.filter(
        user=user,
        is_active=True,
        role='manager',
        organization__is_active=True,
    ).exists()


def can_follow_up_fees(user):
    """Branch managers may track debtors and record tuition receipts in their scope."""
    return bool(
        user.is_authenticated
        and (user.is_super_manager or managed_clubs_for(user).exists())
    )


class PaymentListView(LoginRequiredMixin, UserPassesTestMixin, ListView):
    template_name = 'finance/payment_list.html'
    context_object_name = 'payments'
    paginate_by = 20

    def test_func(self):
        user = self.request.user
        # Students may review their own receipts; branch managers use the
        # debtor/fee-follow-up workflow, not the full transaction ledger.
        return can_manage_finance(user) or (
            not managed_clubs_for(user).exists()
            and Student.objects.filter(user=user).exists()
        )
    
    def get_queryset(self):
        return visible_payments_for(self.request.user).select_related('student__user', 'student__club', 'club')
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['students'] = managed_students_for(self.request.user).filter(is_active=True).select_related('user', 'club')
        return context


class PaymentCreateView(LoginRequiredMixin, UserPassesTestMixin, View):
    def test_func(self): return can_manage_finance(self.request.user)

    def get(self, request):
        students = managed_students_for(request.user).filter(is_active=True).select_related('user', 'club')
        return render(request, 'finance/payment_add.html', {'students': students})
    
    def post(self, request):
        student_id = request.POST.get('student')
        amount_str = request.POST.get('amount', '0').replace(',', '')
        payment_date_str = request.POST.get('payment_date')
        month = request.POST.get('month', '')
        method = request.POST.get('method', 'cash')
        description = request.POST.get('description', '')
        
        # خطاها رو جمع کن
        errors = []
        if not student_id:
            errors.append('هنرجو را انتخاب کنید')
        if not amount_str:
            errors.append('مبلغ را وارد کنید')
        if not payment_date_str:
            errors.append('تاریخ را وارد کنید')
        if not month:
            errors.append('ماه را وارد کنید')
        
        if errors:
            for error in errors:
                messages.error(request, error)
            return redirect('finance:payment_add')
        
        try:
            amount = int(float(amount_str))
            parts = list(map(int, payment_date_str.replace('/', '-').split('-')))
            date = jdatetime.date(*parts)
            student = get_object_or_404(managed_students_for(request.user), pk=student_id)
            
            Payment.objects.create(
                student=student,
                club=club_for_financial_record(request.user, student),
                amount=amount,
                payment_date=date,
                month=month,
                method=method,
                description=description
            )
            messages.success(request, 'پرداخت با موفقیت ثبت شد')
            return redirect('finance:payment_list')
        except Exception as e:
            messages.error(request, f'خطا در ثبت: {e}')
            return redirect('finance:payment_add')


class PaymentEditView(LoginRequiredMixin, UserPassesTestMixin, View):
    def test_func(self): return can_manage_finance(self.request.user)

    def get(self, request, pk):
        payment = get_object_or_404(visible_payments_for(request.user).select_related('student__user', 'student__club'), pk=pk)
        return render(request, 'finance/payment_edit.html', {'payment': payment})
    
    def post(self, request, pk):
        payment = get_object_or_404(visible_payments_for(request.user), pk=pk)
        payment.amount = int(request.POST.get('amount', '0').replace(',', ''))
        date_str = request.POST.get('payment_date')
        if date_str:
            parts = list(map(int, date_str.replace('/', '-').split('-')))
            payment.payment_date = jdatetime.date(*parts)
        payment.month = request.POST.get('month', payment.month)
        payment.method = request.POST.get('method', payment.method)
        payment.save()
        messages.success(request, 'پرداخت بروزرسانی شد')
        return redirect('finance:payment_list')


class PaymentDeleteView(LoginRequiredMixin, UserPassesTestMixin, View):
    def test_func(self): return can_manage_finance(self.request.user)

    def post(self, request, pk):
        payment = get_object_or_404(visible_payments_for(request.user), pk=pk)
        payment.delete()
        messages.success(request, 'پرداخت حذف شد')
        return redirect('finance:payment_list')


class ExpenseListView(LoginRequiredMixin, UserPassesTestMixin, ListView):
    template_name = 'finance/expense_list.html'
    context_object_name = 'expenses'
    paginate_by = 20
    
    def test_func(self):
        return can_manage_finance(self.request.user)
    
    def get_queryset(self):
        user = self.request.user
        return managed_expenses_for(user).select_related('club')


class ExpenseCreateView(LoginRequiredMixin, UserPassesTestMixin, View):
    def test_func(self): return can_manage_finance(self.request.user)
    
    def get(self, request):
        clubs = managed_clubs_for(request.user).filter(is_active=True)
        return render(request, 'finance/expense_add.html', {'clubs': clubs})
    
    def post(self, request):
        club_id = request.POST.get('club')
        title = request.POST.get('title', '')
        amount = request.POST.get('amount', '0').replace(',', '')
        expense_date = request.POST.get('expense_date')
        category = request.POST.get('category', 'other')
        description = request.POST.get('description', '')
        
        if club_id and title and amount and expense_date:
            try:
                parts = list(map(int, expense_date.replace('/', '-').split('-')))
                club = get_object_or_404(managed_clubs_for(request.user).filter(is_active=True), pk=club_id)
                Expense.objects.create(
                    club=club,
                    title=title,
                    amount=int(float(amount)),
                    expense_date=jdatetime.date(*parts),
                    category=category,
                    description=description
                )
                messages.success(request, 'هزینه ثبت شد')
                return redirect('finance:expense_list')
            except Exception as e:
                messages.error(request, str(e))
        else:
            messages.error(request, 'همه فیلدهای ستاره‌دار الزامی است')
        return redirect('finance:expense_add')


class ExpenseEditView(LoginRequiredMixin, UserPassesTestMixin, View):
    def test_func(self): return can_manage_finance(self.request.user)
    
    def get(self, request, pk):
        expense = get_object_or_404(managed_expenses_for(request.user), pk=pk)
        clubs = managed_clubs_for(request.user).filter(is_active=True)
        return render(request, 'finance/expense_edit.html', {'expense': expense, 'clubs': clubs})
    
    def post(self, request, pk):
        expense = get_object_or_404(managed_expenses_for(request.user), pk=pk)
        club_id = request.POST.get('club')
        if club_id:
            expense.club = get_object_or_404(managed_clubs_for(request.user), pk=club_id)
        expense.title = request.POST.get('title', expense.title)
        expense.amount = int(request.POST.get('amount', '0').replace(',', ''))
        date_str = request.POST.get('expense_date')
        if date_str:
            parts = list(map(int, date_str.replace('/', '-').split('-')))
            expense.expense_date = jdatetime.date(*parts)
        expense.category = request.POST.get('category', expense.category)
        expense.description = request.POST.get('description', '')
        expense.save()
        messages.success(request, 'هزینه بروزرسانی شد')
        return redirect('finance:expense_list')


class ExpenseDeleteView(LoginRequiredMixin, UserPassesTestMixin, View):
    def test_func(self): return can_manage_finance(self.request.user)

    def post(self, request, pk):
        expense = get_object_or_404(managed_expenses_for(request.user), pk=pk)
        expense.delete()
        messages.success(request, 'هزینه حذف شد')
        return redirect('finance:expense_list')


def finance_report_period(request):
    try:
        period_months = int(request.GET.get('period', 12))
    except (TypeError, ValueError):
        period_months = 12
    if period_months not in (6, 12, 24):
        period_months = 12

    today = jdatetime.date.today()
    month_starts = []
    for offset in range(period_months - 1, -1, -1):
        month_index = today.year * 12 + today.month - 1 - offset
        year, month_zero_based = divmod(month_index, 12)
        month_starts.append(jdatetime.date(year, month_zero_based + 1, 1))
    period_end = (
        jdatetime.date(today.year + 1, 1, 1)
        if today.month == 12
        else jdatetime.date(today.year, today.month + 1, 1)
    )
    return period_months, month_starts, period_end


class ReportView(LoginRequiredMixin, UserPassesTestMixin, TemplateView):
    template_name = 'finance/report.html'
    
    def test_func(self):
        return can_manage_finance(self.request.user)
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        period_months, month_starts, period_end = finance_report_period(self.request)
        payments, expenses, report_clubs, selected_club = report_finance_querysets(self.request)
        today = jdatetime.date.today()
        income_aggregates = {}
        expense_aggregates = {}
        for index, month_start in enumerate(month_starts):
            next_month = month_starts[index + 1] if index + 1 < len(month_starts) else period_end
            income_aggregates[f'month_{index}'] = Sum(
                'amount', filter=Q(payment_date__gte=month_start, payment_date__lt=next_month)
            )
            expense_aggregates[f'month_{index}'] = Sum(
                'amount', filter=Q(expense_date__gte=month_start, expense_date__lt=next_month)
            )
        monthly_income = payments.aggregate(**income_aggregates)
        monthly_expense = expenses.aggregate(**expense_aggregates)
        chart_months = [
            {
                'label': f'{month_start.year}/{month_start.month:02d}',
                'income': monthly_income[f'month_{index}'] or 0,
                'expense': monthly_expense[f'month_{index}'] or 0,
            }
            for index, month_start in enumerate(month_starts)
        ]

        total_income = sum((month['income'] for month in chart_months), 0)
        total_expense = sum((month['expense'] for month in chart_months), 0)
        chart_max = max(
            (max(month['income'], month['expense']) for month in chart_months),
            default=0,
        )
        for month in chart_months:
            month['income_height'] = round(month['income'] / chart_max * 100, 1) if chart_max else 0
            month['expense_height'] = round(month['expense'] / chart_max * 100, 1) if chart_max else 0

        expense_categories = []
        category_totals = expenses.filter(
            expense_date__gte=month_starts[0],
            expense_date__lt=period_end,
        ).values('category').annotate(total=Sum('amount')).order_by('-total')
        category_labels = dict(Expense.CATEGORY_CHOICES)
        category_palette = ['#ff755e', '#ffc857', '#37c995', '#6285ff', '#b37aff']
        category_offset = 0
        for index, row in enumerate(category_totals):
            percentage = round(row['total'] / total_expense * 100, 1) if total_expense else 0
            expense_categories.append({
                'label': category_labels.get(row['category'], row['category']),
                'total': row['total'],
                'percentage': percentage,
                'start_percentage': round(category_offset, 1),
                'color': category_palette[index % len(category_palette)],
            })
            category_offset += percentage

        payment_method_labels = dict(Payment.METHOD_CHOICES)
        payment_methods = []
        method_totals = payments.filter(
            payment_date__gte=month_starts[0],
            payment_date__lt=period_end,
        ).values('method').annotate(total=Sum('amount')).order_by('-total')
        method_offset = 0
        for index, row in enumerate(method_totals):
            percentage = round(row['total'] / total_income * 100, 1) if total_income else 0
            payment_methods.append({
                'label': payment_method_labels.get(row['method'], row['method']),
                'total': row['total'],
                'percentage': percentage,
                'start_percentage': round(method_offset, 1),
                'color': category_palette[index % len(category_palette)],
            })
            method_offset += percentage

        current_month_start = jdatetime.date(today.year, today.month, 1)
        current_month_end = today + jdatetime.timedelta(days=1)
        if today.month == 1:
            previous_month_start = jdatetime.date(today.year - 1, 12, 1)
        else:
            previous_month_start = jdatetime.date(today.year, today.month - 1, 1)
        previous_month_days = (current_month_start - previous_month_start).days
        comparison_days = min(today.day, previous_month_days)
        previous_period_end = previous_month_start + jdatetime.timedelta(days=comparison_days)

        current_income = payments.filter(
            payment_date__gte=current_month_start, payment_date__lt=current_month_end,
        ).aggregate(total=Sum('amount'))['total'] or 0
        previous_income = payments.filter(
            payment_date__gte=previous_month_start, payment_date__lt=previous_period_end,
        ).aggregate(total=Sum('amount'))['total'] or 0
        current_expense = expenses.filter(
            expense_date__gte=current_month_start, expense_date__lt=current_month_end,
        ).aggregate(total=Sum('amount'))['total'] or 0
        previous_expense = expenses.filter(
            expense_date__gte=previous_month_start, expense_date__lt=previous_period_end,
        ).aggregate(total=Sum('amount'))['total'] or 0

        def change_metrics(current, previous):
            difference = current - previous
            if not previous:
                return {
                    'kind': 'flat' if not current else 'new',
                    'difference': difference,
                }
            percentage = (current - previous) / previous * 100
            if abs(percentage) >= 1000:
                return {
                    'kind': 'multiple',
                    'multiple': round(current / previous, 1),
                    'difference': difference,
                }
            return {
                'kind': 'percent',
                'percentage': round(percentage, 1),
                'difference': difference,
            }

        fee_clubs = report_clubs.filter(pk=selected_club.pk) if selected_club else report_clubs
        report_students = managed_students_for(user).filter(is_active=True)
        if selected_club:
            report_students = report_students.filter(
                Q(club=selected_club)
                | Q(
                    club_memberships__club=selected_club,
                    club_memberships__is_active=True,
                    club__organization_id=F('club_memberships__club__organization_id'),
                )
            )
        report_students = report_students.filter(
            enrollments__is_active=True,
            enrollments__shift__class_group__club__in=fee_clubs,
        ).distinct()

        enrollment_rows = Enrollment.objects.filter(
            student__in=report_students,
            is_active=True,
            student__is_active=True,
            shift__class_group__club__in=fee_clubs,
        ).values_list('student_id', 'enrolled_at', 'monthly_fee')
        enrollment_months = {}
        current_month_index = today.year * 12 + today.month - 1
        for student_id, enrolled_at, monthly_fee in enrollment_rows:
            start_index = enrolled_at.year * 12 + enrolled_at.month - 1
            if start_index <= current_month_index:
                enrollment_months.setdefault(student_id, []).append((start_index, monthly_fee))

        student_ids = list(enrollment_months)
        all_due_months = set()
        monthly_fee_estimates = {}
        for student_id, enrollments in enrollment_months.items():
            enrollments.sort(key=lambda row: row[0])
            month_index = enrollments[0][0]
            active_enrollment_index = 0
            accrued_monthly_fee = 0
            while month_index <= current_month_index:
                while active_enrollment_index < len(enrollments) and enrollments[active_enrollment_index][0] <= month_index:
                    accrued_monthly_fee += enrollments[active_enrollment_index][1]
                    active_enrollment_index += 1
                year, month_zero_based = divmod(month_index, 12)
                month_key = f'{year}/{month_zero_based + 1:02d}'
                pair = (student_id, month_key)
                all_due_months.add(pair)
                monthly_fee_estimates[pair] = accrued_monthly_fee
                month_index += 1

        paid_pairs = set()
        if student_ids and all_due_months:
            month_keys = {month for _, month in all_due_months}
            paid_pairs.update(FeeDue.objects.filter(
                student_id__in=student_ids, month__in=month_keys, is_paid=True,
            ).values_list('student_id', 'month'))
            paid_pairs.update(Payment.objects.filter(
                student_id__in=student_ids, month__in=month_keys,
            ).values_list('student_id', 'month'))
        unpaid_amounts = {
            (student_id, month): amount
            for student_id, month, amount in FeeDue.objects.filter(
                student_id__in=student_ids,
                month__in={month for _, month in all_due_months},
                is_paid=False,
            ).values_list('student_id', 'month', 'amount')
        } if student_ids else {}
        unpaid_pairs = all_due_months - paid_pairs
        unpaid_due_count = len(unpaid_pairs)
        unpaid_due_amount = sum(
            unpaid_amounts.get(pair) or monthly_fee_estimates.get(pair, 0)
            for pair in unpaid_pairs
        )
        context.update({
            'period_months': period_months,
            'report_clubs': report_clubs,
            'selected_club': selected_club,
            'chart_months': chart_months,
            'chart_min_width': max(period_months * 58, 420),
            'expense_categories': expense_categories,
            'payment_methods': payment_methods,
            'current_income': current_income,
            'previous_income': previous_income,
            'current_expense': current_expense,
            'previous_expense': previous_expense,
            'current_comparison_day': today.day,
            'previous_comparison_day': comparison_days,
            'income_change': change_metrics(current_income, previous_income),
            'expense_change': change_metrics(current_expense, previous_expense),
            'total_income': total_income,
            'total_expense': total_expense,
            'balance': total_income - total_expense,
            'unpaid_due_amount': unpaid_due_amount,
            'unpaid_due_count': unpaid_due_count,
        })
        return context


def csv_safe_text(value):
    text = str(value or '')
    if text.startswith(('=', '+', '-', '@', '\t', '\r')):
        return "'" + text
    return text


class ReportExportView(LoginRequiredMixin, UserPassesTestMixin, View):
    def test_func(self):
        return can_manage_finance(self.request.user)

    def get(self, request):
        period_months, month_starts, period_end = finance_report_period(request)
        payments, expenses, _, _ = report_finance_querysets(request)
        start, end = month_starts[0], period_end
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="finance-report-{period_months}-months.csv"'
        response.write(chr(0xfeff))
        writer = csv.writer(response)
        writer.writerow(['نوع', 'تاریخ', 'مبلغ (تومان)', 'هنرجو/عنوان', 'روش/دسته', 'ماه/شعبه', 'توضیحات'])

        for payment in payments.filter(
            payment_date__gte=start, payment_date__lt=end,
        ).select_related('student__user', 'student__club').order_by('payment_date', 'pk'):
            writer.writerow([
                'دریافتی', payment.payment_date, payment.amount,
                csv_safe_text(payment.student.user.get_full_name()), csv_safe_text(payment.get_method_display()),
                csv_safe_text(f"{payment.month} / {(payment.club or payment.student.club).name}"),
                csv_safe_text(payment.description),
            ])

        for expense in expenses.filter(
            expense_date__gte=start, expense_date__lt=end,
        ).select_related('club').order_by('expense_date', 'pk'):
            writer.writerow([
                'هزینه', expense.expense_date, expense.amount,
                csv_safe_text(expense.title), csv_safe_text(expense.get_category_display()),
                csv_safe_text(expense.club.name), csv_safe_text(expense.description),
            ])
        return response


class FeeAddView(LoginRequiredMixin, UserPassesTestMixin, View):
    def test_func(self):
        return can_follow_up_fees(self.request.user)

    def post(self, request, student_pk):
        student = get_object_or_404(managed_students_for(request.user), pk=student_pk)
        month = request.POST.get('month')
        amount = request.POST.get('amount')
        paid_at_str = request.POST.get('paid_at')

        paid_at = None
        if paid_at_str:
            try:
                parts = list(map(int, paid_at_str.replace('/', '-').split('-')))
                paid_at = jdatetime.date(*parts)
            except:
                pass

        amount_value = int(amount) if amount else 0
        payment_date = paid_at or jdatetime.date.today()
        description = f'شهریه {month}'
        with transaction.atomic():
            FeeDue.objects.update_or_create(
                student=student,
                month=month,
                defaults={
                    'amount': amount_value,
                    'is_paid': True,
                    'paid_at': payment_date,
                },
            )
            # Re-submitting the fee form updates its matching receipt rather
            # than creating duplicate income rows for the same student/month.
            payment = Payment.objects.filter(
                student=student,
                month=month,
                method='cash',
                description=description,
            ).order_by('-pk').first()
            if payment:
                payment.club = club_for_financial_record(request.user, student)
                payment.amount = amount_value
                payment.payment_date = payment_date
                payment.save(update_fields=['club', 'amount', 'payment_date'])
            else:
                Payment.objects.create(
                    student=student,
                    club=club_for_financial_record(request.user, student),
                    amount=amount_value,
                    payment_date=payment_date,
                    month=month,
                    method='cash',
                    description=description,
                )

        messages.success(request, f'شهریه {month} ثبت شد')
        if request.POST.get('return_to') == 'debtor_list':
            params = {'month': request.POST.get('return_month') or month}
            return_branch = request.POST.get('return_branch', '').strip()
            if return_branch.isdigit():
                params['branch'] = return_branch
                return_shift = request.POST.get('return_shift', '').strip()
                if return_shift.isdigit():
                    params['shift'] = return_shift
            search_query = request.POST.get('return_q', '').strip()
            if search_query:
                params['q'] = search_query
            return redirect(f"{reverse('finance:debtor_list')}?{urlencode(params)}")
        return redirect('students:student_detail', pk=student.pk)


class FeeEditView(LoginRequiredMixin, UserPassesTestMixin, View):
    def test_func(self):
        return can_manage_finance(self.request.user)

    def post(self, request, pk):
        due = get_object_or_404(
            FeeDue.objects.filter(student__in=managed_students_for(request.user)),
            pk=pk,
        )
        due.amount = int(request.POST.get('amount', '0').replace(',', ''))
        due.month = request.POST.get('month', due.month)
        paid_at_str = request.POST.get('paid_at')
        if paid_at_str:
            try:
                parts = list(map(int, paid_at_str.replace('/', '-').split('-')))
                due.paid_at = jdatetime.date(*parts)
            except:
                pass
        due.save()
        messages.success(request, 'شهریه بروزرسانی شد')
        return redirect('students:student_detail', pk=due.student.pk)


class FeeDeleteView(LoginRequiredMixin, UserPassesTestMixin, View):
    def test_func(self):
        return can_manage_finance(self.request.user)

    def post(self, request, pk):
        due = get_object_or_404(
            FeeDue.objects.filter(student__in=managed_students_for(request.user)),
            pk=pk,
        )
        student_pk = due.student.pk
        due.delete()
        messages.success(request, 'شهریه حذف شد')
        return redirect('students:student_detail', pk=student_pk)


class DebtorListView(LoginRequiredMixin, UserPassesTestMixin, ListView):
    template_name = 'finance/debtor_list.html'
    context_object_name = 'debtors'
    paginate_by = 20

    def test_func(self):
        return can_follow_up_fees(self.request.user)

    def get_queryset(self):
        # 1. گرفتن ماه انتخاب شده از URL (با فرمت YYYY/MM)
        month_param = self.request.GET.get('month')
        today = jdatetime.date.today()
        
        if month_param:
            try:
                year, month = map(int, month_param.split('/'))
                self.selected_month = f"{year}/{month:02d}"
            except (ValueError, TypeError):
                self.selected_month = f"{today.year}/{today.month:02d}"
        else:
            self.selected_month = f"{today.year}/{today.month:02d}"

        self.search_query = self.request.GET.get('q', '').strip()
        normalized_query = self.search_query.translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789'))

        self.available_clubs = managed_clubs_for(self.request.user).filter(is_active=True)
        active_organization_id = getattr(self.request, 'active_organization_id', None)
        if active_organization_id:
            self.available_clubs = self.available_clubs.filter(organization_id=active_organization_id)
        self.available_clubs = self.available_clubs.select_related('organization').order_by('name')
        requested_club = self.request.GET.get('branch', '').strip()
        requested_club = requested_club.translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789'))
        self.selected_club = (
            self.available_clubs.filter(pk=requested_club).first()
            if requested_club.isdigit() else None
        )
        self.invalid_club_filter = bool(requested_club and not self.selected_club)

        self.available_shifts = Shift.objects.none()
        if self.selected_club:
            self.available_shifts = Shift.objects.filter(
                class_group__club=self.selected_club,
                class_group__is_active=True,
                is_active=True,
            ).select_related('class_group').order_by('start_time', 'name')
        requested_shift = self.request.GET.get('shift', '').strip()
        requested_shift = requested_shift.translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789'))
        self.selected_shift = (
            self.available_shifts.filter(pk=requested_shift).first()
            if requested_shift.isdigit() else None
        )
        self.invalid_shift_filter = bool(requested_shift and not self.selected_shift)

        # 2. پیدا کردن هنرجویان فعال بدهکار در شعبه و شیفت مجاز
        active_students = managed_students_for(self.request.user).filter(
            is_active=True,
            enrollments__is_active=True,
            enrollments__shift__class_group__club__in=self.available_clubs,
        ).distinct()
        if self.selected_club:
            active_students = active_students.filter(
                enrollments__shift__class_group__club=self.selected_club,
                enrollments__is_active=True,
            ).distinct()
        if self.selected_shift:
            active_students = active_students.filter(
                enrollments__shift=self.selected_shift,
                enrollments__is_active=True,
            ).distinct()
        if self.invalid_club_filter or self.invalid_shift_filter:
            active_students = active_students.none()
        # Match each word independently so full names work in either order;
        # normalize Persian/Arabic digits so phone searches work on mobile keyboards.
        for term in normalized_query.split():
            active_students = active_students.filter(
                Q(user__first_name__icontains=term)
                | Q(user__last_name__icontains=term)
                | Q(user__phone__icontains=term)
                | Q(student_code__icontains=term)
            )
        
        paid_ids = set(
            FeeDue.objects.filter(
                student__in=active_students,
                month=self.selected_month,
                is_paid=True
            ).values_list('student_id', flat=True)
        )
        # پرداخت‌هایی که مستقیماً در Payment ثبت شده‌اند نیز باید پرداخت‌شده محسوب شوند.
        paid_ids.update(
            Payment.objects.filter(
                student__in=active_students,
                month=self.selected_month
            ).values_list('student_id', flat=True)
        )

        return active_students.exclude(id__in=paid_ids).order_by('user__first_name')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['selected_month'] = self.selected_month
        context['search_query'] = self.search_query
        context['available_clubs'] = self.available_clubs
        context['selected_club'] = self.selected_club
        context['invalid_club_filter'] = self.invalid_club_filter
        context['available_shifts'] = self.available_shifts
        context['selected_shift'] = self.selected_shift
        context['invalid_shift_filter'] = self.invalid_shift_filter
        context['months'] = self.get_last_12_months()
        
        context['total_debtors'] = self.object_list.count() if self.object_list else 0
        page_students = list(context['debtors'])
        student_ids = [student.pk for student in page_students]
        clubs = self.available_clubs
        if self.selected_club:
            clubs = clubs.filter(pk=self.selected_club.pk)
        enrollments = Enrollment.objects.filter(
            student_id__in=student_ids,
            is_active=True,
            student__is_active=True,
            shift__class_group__club__in=clubs,
        )
        if self.selected_shift:
            enrollments = enrollments.filter(shift=self.selected_shift)
        enrollments = enrollments.values_list('student_id', 'enrolled_at', 'monthly_fee')

        first_month_index = {}
        monthly_fee_totals = {}
        for student_id, enrolled_at, monthly_fee in enrollments:
            month_index = enrolled_at.year * 12 + enrolled_at.month - 1
            first_month_index[student_id] = min(first_month_index.get(student_id, month_index), month_index)
            monthly_fee_totals[student_id] = monthly_fee_totals.get(student_id, 0) + monthly_fee

        today = jdatetime.date.today()
        current_month_index = today.year * 12 + today.month - 1
        month_ranges = {}
        all_months = set()
        for student_id, start_index in first_month_index.items():
            months = []
            for index in range(start_index, current_month_index + 1):
                year, month_zero_based = divmod(index, 12)
                months.append(f'{year}/{month_zero_based + 1:02d}')
            month_ranges[student_id] = months
            all_months.update(months)

        def normalize_month(value):
            try:
                year, month = map(int, str(value).replace('-', '/').split('/')[:2])
                if 1 <= month <= 12:
                    return f'{year}/{month:02d}'
            except (TypeError, ValueError):
                pass
            return None

        paid_pairs = set()
        if student_ids:
            paid_pairs.update(
                (student_id, normalized_month)
                for student_id, month in FeeDue.objects.filter(
                    student_id__in=student_ids, is_paid=True,
                ).values_list('student_id', 'month')
                if (normalized_month := normalize_month(month))
            )
            paid_pairs.update(
                (student_id, normalized_month)
                for student_id, month in Payment.objects.filter(
                    student_id__in=student_ids,
                ).values_list('student_id', 'month')
                if (normalized_month := normalize_month(month))
            )

        for student in page_students:
            student.unpaid_months = [
                month for month in month_ranges.get(student.pk, [])
                if (student.pk, month) not in paid_pairs
            ]
            student.unpaid_month_count = len(student.unpaid_months)
            student.expected_monthly_fee = monthly_fee_totals.get(student.pk, 0)
        
        return context

    def get_last_12_months(self):
        """ساخت لیست ۱۲ ماه اخیر برای dropdown"""
        today = jdatetime.date.today()
        months = []
        for i in range(12):
            d = jdatetime.date(today.year, today.month, 1)
            if i > 0:
                # رفتن به ماه قبل
                for _ in range(i):
                    d = d - jdatetime.timedelta(days=d.day)
            months.append(f"{d.year}/{d.month:02d}")
        return months
