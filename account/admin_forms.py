import json
import re
from decimal import Decimal

import jdatetime
from django import forms
from django.core.files.uploadedfile import UploadedFile
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from account.domain.workout_prescriptions import (
    is_valid_repetition_prescription,
    parse_set_prescription,
)
from account.domain.automatic_program_rules import (
    AGONIST_ANTAGONIST_PAIRS,
    MAX_MOVEMENTS_PER_SESSION,
    MIN_MOVEMENTS_PER_SESSION,
    session_count_error,
)
from account.domain.exercise_goals import canonical_goal_key
from account.domain.nutrition_food_tags import (
    CUISINE_TAG_CHOICES,
    DIETARY_PATTERN_TAG_CHOICES,
    EXCLUSION_TAG_CHOICES,
    GOAL_TAG_CHOICES,
    MEAL_SLOT_CHOICES,
    SOMATOTYPE_TAG_CHOICES,
)
from account.domain.nutrition_patterns import (
    PLANT_BASED_UI_VALUE,
    PLANT_BASED_STORED_VALUES,
    PLANT_BASED_VARIANT_CHOICES,
    plant_based_form_state,
    ui_pattern_choices,
)
from account.froms import INPUT_CLASS
from account.models import (
    BodyCircumferenceMeasurement,
    CaliperMeasurement,
    ClientDocument,
    ClientMedia,
    CardioExercise,
    CoachSubscriptionPlan,
    CorrectiveExercise,
    AthleteTrainingProfile,
    CALIPER_PROTOCOL_VERSION,
    CIRCUMFERENCE_PROTOCOL_VERSION,
    Exercise,
    ExerciseBodyPart,
    ExerciseMovementType,
    Muscle,
    MeasurementMethod,
    WeightMeasurementMethod,
    User,
    UserHealthRecord,
    WorkoutProgram,
    ExerciseAbnormalityType,
    ExerciseDifficultyLevel,
    ExerciseEquipmentType,
    ExerciseGoal,
    ExerciseMovementFeature,
    ExerciseRepetitionType,
    ExerciseRestType,
    ExerciseSetType,
    ExerciseSportType,
    ExerciseTrainingMethod,
    TrainingGoal,
    ProgramTemplate,
    MuscleVolumeLandmark,
    AgeTrainingRule,
    SomatotypeTrainingRule,
    SomatotypeAssessment,
    NutritionPreferenceProfile,
    NutritionFoodItem,
    NutritionRecommendationPlan,
    SupplementCatalogItem,
    SupplementRecommendationRule,
)
from account.utils import calculate_age_from_jalali, combine_fullname, normalize_digits, normalize_phone_number
from account.validators import validate_audio_upload, validate_image_upload, validate_media_upload, validate_pdf_upload, validate_video_upload
from account.services.exercise_goal_service import ExerciseGoalService
from account.services.somatotype_service import FORMULA_VERSION


class AdminUserSearchForm(forms.Form):
    query = forms.CharField(
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": INPUT_CLASS,
                "placeholder": _("نام یا شماره همراه کاربر را وارد کنید"),
            }
        ),
    )


class AdminCommentModerationForm(forms.Form):
    action = forms.ChoiceField(
        choices=(
            ("approve", _("تایید و انتشار")),
            ("reject", _("رد و عدم انتشار")),
            ("respond", _("ثبت پاسخ")),
        ),
        widget=forms.HiddenInput,
    )
    response = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": INPUT_CLASS,
                "rows": 3,
                "placeholder": _("پاسخ مدیر (اختیاری)") ,
            }
        ),
    )

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("action") == "respond" and not (cleaned_data.get("response") or "").strip():
            self.add_error("response", _("برای ثبت پاسخ، متن پاسخ را وارد کنید."))
        return cleaned_data


class AdminPersonalInfoForm(forms.ModelForm):
    experience_months = forms.IntegerField(
        required=False,
        min_value=0,
        max_value=1200,
        label=_("سابقهٔ تمرین (ماه)"),
        help_text=_("۰ تا ۵ ماه: مبتدی؛ ۵ تا ۲۴ ماه: مقدماتی؛ ۲۴ تا ۴۸ ماه: متوسط؛ ۴۸ تا ۷۲ ماه: پیشرفته؛ از ۷۲ ماه: بسیار پیشرفته."),
        widget=forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 1200, "step": 1, "dir": "ltr"}),
    )

    class Meta:
        model = User
        fields = (
            "first_name",
            "last_name",
            "display_name",
            "phone",
            "blood_group",
            "gender",
            "birth_date_jalali",
            "activity_level",
            "coach",
        )
        widgets = {
            "first_name": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("نام")}),
            "last_name": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("نام خانوادگی")}),
            "display_name": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("نام کاربری")}),
            "phone": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("شماره تماس"), "dir": "ltr"}),
            "blood_group": forms.Select(attrs={"class": INPUT_CLASS}),
            "gender": forms.Select(attrs={"class": INPUT_CLASS}),
            "birth_date_jalali": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("تاریخ تولد (فرمت: سال/ماه/روز)")}),
            "activity_level": forms.Select(attrs={"class": INPUT_CLASS}),
            "coach": forms.Select(attrs={"class": INPUT_CLASS}),
        }
        labels = {
            "display_name": _("نام کاربری"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        profile = AthleteTrainingProfile.objects.filter(user_id=self.instance.pk).first() if self.instance.pk else None
        self.fields["experience_months"].initial = (
            profile.experience_months
            if profile and profile.experience_months is not None
            else profile.experience_years * 12
            if profile and profile.experience_years is not None
            else None
        )
        if "coach" in self.fields:
            self.fields["coach"].queryset = User.objects.filter(Q(is_admin=True) | Q(is_coach=True), is_active=True)
            self.fields["coach"].required = False
            self.fields["coach"].empty_label = _("بدون مربی")

    def clean(self):
        cleaned_data = super().clean()
        first_name = cleaned_data.get("first_name", "")
        last_name = cleaned_data.get("last_name", "")
        combined = combine_fullname(first_name, last_name)
        if combined and User.objects.filter(fullname=combined).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_("این نام و نام خانوادگی قبلاً ثبت شده است."))
        cleaned_data["fullname"] = combined
        return cleaned_data

    def save_training_profile(self):
        months = self.cleaned_data.get("experience_months")
        AthleteTrainingProfile.objects.update_or_create(
            user=self.instance,
            defaults={
                "experience_months": months,
                "experience_years": months // 12 if months is not None else None,
            },
        )

    def save(self, commit=True):
        instance = super().save(commit=False)
        if self.cleaned_data.get("fullname"):
            instance.fullname = self.cleaned_data["fullname"]
        instance.age = calculate_age_from_jalali(self.cleaned_data.get("birth_date_jalali"))
        if commit:
            instance.save()
        return instance


class JalaliDateField(forms.DateField):
    """Accept Jalali text, return Gregorian ``date`` values for model fields."""

    def to_python(self, value):
        if value in self.empty_values:
            return None
        if hasattr(value, "year") and hasattr(value, "month") and hasattr(value, "day"):
            return value

        raw = normalize_digits(str(value).strip())
        parts = raw.replace("-", "/").split("/")
        if len(parts) == 3 and parts[0].isdigit() and 1300 <= int(parts[0]) <= 1600:
            try:
                return jdatetime.date(int(parts[0]), int(parts[1]), int(parts[2])).togregorian()
            except ValueError as exc:
                raise forms.ValidationError(_("تاریخ شمسی معتبر نیست.")) from exc
        return super().to_python(raw)

    def prepare_value(self, value):
        if hasattr(value, "year") and hasattr(value, "month") and hasattr(value, "day"):
            try:
                return jdatetime.date.fromgregorian(date=value).strftime("%Y/%m/%d")
            except (TypeError, ValueError):
                return value
        return value


def _jalali_date_widget():
    return forms.TextInput(
        attrs={
            "class": INPUT_CLASS,
            "dir": "ltr",
            "inputmode": "numeric",
            "placeholder": "۱۴۰۵/۰۱/۰۱",
            "autocomplete": "off",
        }
    )


class AdminHealthRecordForm(forms.ModelForm):
    abnormality_type = forms.ModelChoiceField(
        queryset=ExerciseAbnormalityType.objects.order_by("name"),
        required=False,
        label=_("ناهنجاری"),
        empty_label=_("انتخاب ناهنجاری"),
        widget=forms.Select(attrs={"class": INPUT_CLASS, "data-health-record-abnormality": "true"}),
    )
    onset_date = JalaliDateField(
        required=False,
        label=_("تاریخ شروع"),
        help_text=_("تاریخ شمسی را با قالب سال/ماه/روز وارد کنید."),
        widget=_jalali_date_widget(),
    )
    resolved_date = JalaliDateField(
        required=False,
        label=_("تاریخ برطرف‌شدن"),
        help_text=_("تاریخ شمسی را با قالب سال/ماه/روز وارد کنید."),
        widget=_jalali_date_widget(),
    )
    recorded_at = JalaliDateField(
        required=True,
        initial=timezone.localdate,
        label=_("تاریخ ثبت"),
        help_text=_("تاریخ شمسی را با قالب سال/ماه/روز وارد کنید."),
        widget=_jalali_date_widget(),
    )

    class Meta:
        model = UserHealthRecord
        fields = (
            "category", "title", "abnormality_type", "details", "body_region", "affected_side", "severity",
            "onset_date", "status", "resolved_date", "training_restriction",
            "training_restriction_notes", "recorded_at",
        )
        widgets = {
            "category": forms.Select(attrs={"class": INPUT_CLASS, "data-health-record-category": "true"}),
            "title": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("مثلاً زانو درد یا داروی مصرفی")}),
            "details": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 4, "placeholder": _("توضیحات تکمیلی را وارد کنید")}),
            "body_region": forms.Select(attrs={"class": INPUT_CLASS}),
            "affected_side": forms.Select(attrs={"class": INPUT_CLASS}),
            "severity": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 10, "step": 1}),
            "status": forms.Select(attrs={"class": INPUT_CLASS}),
            "training_restriction": forms.CheckboxInput(attrs={"class": "coach-request-checkbox"}),
            "training_restriction_notes": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Older admin submissions did not include lifecycle status. Keep the
        # default active state while allowing those records to be edited.
        self.fields["status"].required = False
        self.fields["title"].required = False
        category = self.data.get(self.add_prefix("category")) if self.is_bound else getattr(self.instance, "category", "")
        self.fields["abnormality_type"].required = category == UserHealthRecord.CategoryChoices.ABNORMALITY
        self.fields["title"].required = category != UserHealthRecord.CategoryChoices.ABNORMALITY

    def clean(self):
        cleaned = super().clean()
        category = cleaned.get("category")
        if category == UserHealthRecord.CategoryChoices.ABNORMALITY:
            abnormality = cleaned.get("abnormality_type")
            if abnormality:
                cleaned["title"] = abnormality.name
            elif "abnormality_type" in self.fields:
                self.add_error("abnormality_type", _("یک ناهنجاری از فهرست انتخاب کنید."))
        else:
            cleaned["abnormality_type"] = None
            if "title" in self.fields and not cleaned.get("title"):
                self.add_error("title", _("عنوان را وارد کنید."))
        if not cleaned.get("status"):
            cleaned["status"] = UserHealthRecord.Status.ACTIVE
        onset = cleaned.get("onset_date")
        resolved = cleaned.get("resolved_date")
        if onset and resolved and resolved < onset:
            self.add_error("resolved_date", _("تاریخ برطرف‌شدن نمی‌تواند پیش از تاریخ شروع باشد."))
        if cleaned.get("training_restriction") and not cleaned.get("training_restriction_notes"):
            self.add_error("training_restriction_notes", _("توضیح کوتاه محدودیت تمرینی را وارد کنید."))
        return cleaned


class AdminHealthRecordAudioForm(forms.Form):
    audio = forms.FileField(
        required=False,
        label=_("توضیح صوتی (اختیاری)"),
        widget=forms.ClearableFileInput(attrs={"class": INPUT_CLASS, "accept": "audio/*"}),
    )

    def clean_audio(self):
        return validate_audio_upload(self.cleaned_data.get("audio"))


class DailyMoodForm(forms.Form):
    entry_date = JalaliDateField(
        # Dates are shown and accepted in the Jalali calendar on the profile.
        label=_("تاریخ ثبت"),
        help_text=_("تاریخ را با قالب سال/ماه/روز شمسی وارد کنید."),
        widget=forms.TextInput(
            attrs={
                "class": INPUT_CLASS,
                "dir": "ltr",
                "inputmode": "numeric",
                "placeholder": "۱۴۰۵/۰۸/۲۰",
                "autocomplete": "off",
            }
        ),
    )

    anxiety_score = forms.IntegerField(label=_("میزان اضطراب"), min_value=0, max_value=10, widget=forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 10, "inputmode": "numeric"}))
    motivation_score = forms.IntegerField(label=_("میزان انگیزه"), min_value=0, max_value=10, widget=forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 10, "inputmode": "numeric"}))
    sleep_quality_score = forms.IntegerField(label=_("کیفیت خواب"), min_value=0, max_value=10, widget=forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 10, "inputmode": "numeric"}))
    training_satisfaction_score = forms.IntegerField(label=_("رضایت از کیفیت تمرین"), min_value=0, max_value=10, widget=forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 10, "inputmode": "numeric"}))
    training_readiness_score = forms.IntegerField(
        label=_("آمادگی جسمی برای تمرین"),
        min_value=0,
        max_value=10,
        required=False,
        help_text=_("اختیاری؛ خستگی و کوفتگی امروز را در امتیاز آمادگی لحاظ کنید."),
        widget=forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 10, "inputmode": "numeric"}),
    )
    fatigue_score = forms.IntegerField(
        label=_("خستگی"), min_value=0, max_value=10, required=False,
        help_text=_("۰ یعنی بدون خستگی و ۱۰ یعنی خستگی بسیار زیاد."),
        widget=forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 10, "inputmode": "numeric"}),
    )
    muscle_soreness_score = forms.IntegerField(
        label=_("کوفتگی عضلانی"), min_value=0, max_value=10, required=False,
        help_text=_("۰ یعنی بدون کوفتگی و ۱۰ یعنی کوفتگی بسیار زیاد."),
        widget=forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 10, "inputmode": "numeric"}),
    )
    resting_heart_rate_bpm = forms.IntegerField(
        label=_("ضربان قلب استراحت صبحگاهی"),
        min_value=30,
        max_value=220,
        widget=forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 30, "max": 220, "inputmode": "numeric"}),
    )
    heart_rate_measured_at = forms.DateTimeField(
        required=False,
        label=_("زمان واقعی سنجش ضربان (اختیاری)"),
        help_text=_("اگر زمان دقیق را نمی‌دانید خالی بگذارید؛ زمان ثبت با زمان سنجش یکی فرض نمی‌شود."),
        widget=forms.DateTimeInput(attrs={"class": INPUT_CLASS, "type": "datetime-local", "dir": "ltr"}),
    )

    def clean_entry_date(self):
        value = self.cleaned_data["entry_date"]
        if value > timezone.localdate():
            raise forms.ValidationError(_("تاریخ ثبت نمی‌تواند در آینده باشد."))
        return value

    def clean_heart_rate_measured_at(self):
        value = self.cleaned_data.get("heart_rate_measured_at")
        if value and timezone.is_naive(value):
            value = timezone.make_aware(value, timezone.get_current_timezone())
        if value and value > timezone.now():
            raise forms.ValidationError(_("زمان سنجش نمی‌تواند در آینده باشد."))
        return value


class AdminUserCreateForm(forms.ModelForm):
    password = forms.CharField(
        label=_("رمز عبور (برای ورود به اپ)"),
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "dir": "ltr"}),
        help_text=_("برای ورود کاربر به اپ استفاده می‌شود"),
    )

    class Meta:
        model = User
        fields = ("first_name", "last_name", "phone", "blood_group", "gender", "birth_date_jalali", "activity_level", "coach")
        widgets = {
            "first_name": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("نام")}),
            "last_name": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("نام خانوادگی")}),
            "phone": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("شماره تماس"), "dir": "ltr"}),
            "blood_group": forms.Select(attrs={"class": INPUT_CLASS}),
            "gender": forms.Select(attrs={"class": INPUT_CLASS}),
            "birth_date_jalali": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("تاریخ تولد (فرمت: سال/ماه/روز)")}),
            "activity_level": forms.Select(attrs={"class": INPUT_CLASS}),
            "coach": forms.Select(attrs={"class": INPUT_CLASS}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "coach" in self.fields:
            self.fields["coach"].queryset = User.objects.filter(Q(is_admin=True) | Q(is_coach=True), is_active=True)
            self.fields["coach"].required = False
            self.fields["coach"].empty_label = _("بدون مربی")

    def clean_phone(self):
        normalized = normalize_phone_number(self.cleaned_data["phone"])
        if len(normalized) != 11 or not normalized.isdigit():
            raise forms.ValidationError(_("شماره تماس معتبر نیست."))
        return normalized

    def clean(self):
        cleaned_data = super().clean()
        combined = combine_fullname(cleaned_data.get("first_name", ""), cleaned_data.get("last_name", ""))
        if combined and User.objects.filter(fullname=combined).exists():
            raise forms.ValidationError(_("این نام و نام خانوادگی قبلاً ثبت شده است."))
        cleaned_data["fullname"] = combined
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.fullname = self.cleaned_data["fullname"]
        instance.age = calculate_age_from_jalali(self.cleaned_data.get("birth_date_jalali"))
        if commit:
            instance.save()
        return instance


class CoachAthleteCreateForm(AdminUserCreateForm):
    class Meta(AdminUserCreateForm.Meta):
        fields = (
            "first_name",
            "last_name",
            "phone",
            "blood_group",
            "gender",
            "birth_date_jalali",
            "activity_level",
        )


def _clean_measurement_date(raw):
    raw = normalize_digits(str(raw or "").strip())
    if not raw:
        return raw
    parts = raw.replace("-", "/").split("/")
    try:
        if len(parts) == 3 and parts[0].isdigit() and 1300 <= int(parts[0]) <= 1600:
            date_value = jdatetime.date(*(int(part) for part in parts)).togregorian()
        else:
            from django.utils.dateparse import parse_date

            date_value = parse_date(raw)
    except (TypeError, ValueError):
        date_value = None
    if date_value is None:
        raise forms.ValidationError(_("تاریخ را به شکل YYYY/MM/DD شمسی یا YYYY-MM-DD میلادی وارد کنید."))
    if date_value > timezone.localdate():
        raise forms.ValidationError(_("تاریخ اندازه‌گیری نمی‌تواند در آینده باشد."))
    return raw


class AdminCircumferenceForm(forms.ModelForm):
    class Meta:
        model = BodyCircumferenceMeasurement
        exclude = ("user", "recorded_at", "measured_at", "measurement_source", "measured_by", "legacy_id")
        widgets = {
            "measured_at_jalali": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("تاریخ ثبت (فرمت: سال/ماه/روز)")}),
            "measurement_method": forms.Select(attrs={"class": INPUT_CLASS}),
            "weight_measurement_method": forms.Select(attrs={"class": INPUT_CLASS}),
            "protocol_version": forms.TextInput(attrs={"class": INPUT_CLASS, "readonly": "readonly", "dir": "ltr"}),
            **{field: forms.NumberInput(attrs={"class": INPUT_CLASS, "step": "0.1", "dir": "ltr", "data-select-all-on-focus": "true"}) for field in (
                "height_cm",
                "weight_kg",
                "wrist_cm",
                "forearm_cm",
                "arm_rest_cm",
                "arm_flexed_cm",
                "wrist_left_cm",
                "forearm_left_cm",
                "arm_rest_left_cm",
                "arm_flexed_left_cm",
                "head_cm",
                "neck_cm",
                "chest_cm",
                "shoulders_cm",
                "waist_cm",
                "abdomen_cm",
                "hips_cm",
                "thigh_cm",
                "calf_cm",
                "thigh_left_cm",
                "calf_left_cm",
                "sit_height_cm",
                "leg_length_cm",
                "shoulder_width_cm",
                "hip_width_cm",
                "elbow_width_cm",
                "knee_width_cm",
                "arm_length_cm",
            )},
        }

    def __init__(
        self,
        *args,
        require_weight_measurement_method=True,
        system_managed_metadata=True,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.require_weight_measurement_method = require_weight_measurement_method
        self.fields["trial_number"].required = False
        if system_managed_metadata:
            protocol_version = (
                self.instance.protocol_version
                if self.instance.pk
                else CIRCUMFERENCE_PROTOCOL_VERSION
            )
            self.initial["protocol_version"] = protocol_version
            self.fields["protocol_version"].initial = protocol_version
            self.fields["protocol_version"].disabled = True
            self.fields["protocol_version"].help_text = _(
                "نسخه پروتکل به‌صورت خودکار توسط سیستم تعیین می‌شود."
            )
            self.fields.pop("trial_number")
        self.fields["measurement_method"].required = False
        self.fields["weight_measurement_method"].required = False
        self.fields["weight_measurement_method"].help_text = _(
            "اگر وزن را ثبت می‌کنید، روش اندازه‌گیری وزن را هم انتخاب کنید."
        )

    def clean(self):
        cleaned = super().clean()
        cleaned.setdefault("measurement_method", MeasurementMethod.TAPE)
        if not cleaned.get("measurement_method"):
            cleaned["measurement_method"] = MeasurementMethod.TAPE
        if "trial_number" in cleaned and not cleaned.get("trial_number"):
            cleaned["trial_number"] = 1
        weight = cleaned.get("weight_kg")
        weight_method = cleaned.get("weight_measurement_method")
        if weight is not None and self.require_weight_measurement_method and not weight_method:
            self.add_error("weight_measurement_method", _("برای ثبت وزن، روش اندازه‌گیری آن را انتخاب کنید."))
        elif weight is None:
            cleaned["weight_measurement_method"] = ""
        for name, field in self.fields.items():
            if not isinstance(field, forms.DecimalField):
                continue
            value = cleaned.get(name)
            if value is not None and value <= 0:
                self.add_error(name, _("مقدار باید بزرگ‌تر از صفر باشد."))
        weight = cleaned.get("weight_kg")
        height = cleaned.get("height_cm")
        if weight is not None and not 20 <= weight <= 400:
            self.add_error("weight_kg", _("وزن باید بین ۲۰ و ۴۰۰ کیلوگرم باشد."))
        if height is not None and not 50 <= height <= 260:
            self.add_error("height_cm", _("قد باید بین ۵۰ و ۲۶۰ سانتی‌متر باشد."))
        return cleaned

    def clean_measured_at_jalali(self):
        return _clean_measurement_date(self.cleaned_data.get("measured_at_jalali"))


class AdminCaliperForm(forms.ModelForm):
    class Meta:
        model = CaliperMeasurement
        exclude = ("user", "recorded_at", "measured_at", "measurement_source", "measured_by", "legacy_id")
        widgets = {
            "measured_at_jalali": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("تاریخ ثبت (فرمت: سال/ماه/روز)")}),
            "measurement_method": forms.Select(attrs={"class": INPUT_CLASS}),
            "protocol_version": forms.TextInput(attrs={"class": INPUT_CLASS, "readonly": "readonly", "dir": "ltr"}),
            **{field: forms.NumberInput(attrs={"class": INPUT_CLASS, "step": "0.1", "dir": "ltr", "data-select-all-on-focus": "true"}) for field in (
                "chest_armpit_men_mm",
                "axilla_mm",
                "subscapular_mm",
                "abdominal_mm",
                "suprailiac_mm",
                "chest_mm",
                "biceps_mm",
                "triceps_mm",
                "thigh_mm",
                "calf_mm",
            )},
        }

    def __init__(self, *args, system_managed_metadata=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["trial_number"].required = False
        if system_managed_metadata:
            protocol_version = (
                self.instance.protocol_version
                if self.instance.pk
                else CALIPER_PROTOCOL_VERSION
            )
            self.initial["protocol_version"] = protocol_version
            self.fields["protocol_version"].initial = protocol_version
            self.fields["protocol_version"].disabled = True
            self.fields["protocol_version"].help_text = _(
                "نسخه پروتکل به‌صورت خودکار توسط سیستم تعیین می‌شود."
            )
            self.fields.pop("trial_number")
        self.fields["measurement_method"].required = False

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("measurement_method"):
            cleaned["measurement_method"] = MeasurementMethod.SKINFOLD_CALIPER
        if "trial_number" in cleaned and not cleaned.get("trial_number"):
            cleaned["trial_number"] = 1
        for name, field in self.fields.items():
            if not isinstance(field, forms.DecimalField):
                continue
            value = cleaned.get(name)
            if value is not None and value <= 0:
                self.add_error(name, _("مقدار باید بزرگ‌تر از صفر باشد."))
        return cleaned

    def clean_measured_at_jalali(self):
        return _clean_measurement_date(self.cleaned_data.get("measured_at_jalali"))


class SomatotypeAssessmentForm(forms.ModelForm):
    source_measurement_date = forms.ChoiceField(
        label=_("پرکردن از اندازه‌گیری‌های ثبت‌شده"),
        required=False,
        choices=(("", _("تاریخ اندازه‌گیری را انتخاب کنید")),),
        help_text=_("با انتخاب تاریخ، مقادیر موجود دورسنجی و کالیپر در فیلدهای متناظر قرار می‌گیرند؛ خانه‌های خالی را تکمیل کنید."),
        widget=forms.Select(attrs={"class": INPUT_CLASS, "data-somatotype-source-date": "true"}),
    )

    class Meta:
        model = SomatotypeAssessment
        fields = (
            "measured_on", "measurement_source", "protocol_version", "protocol_confirmed",
            "stature_method", "weight_method", "tape_method", "skinfold_method", "breadth_method",
            "height_cm", "weight_kg", "triceps_skinfold_mm", "subscapular_skinfold_mm",
            "supraspinale_skinfold_mm", "medial_calf_skinfold_mm", "humerus_breadth_cm",
            "femur_breadth_cm", "flexed_arm_girth_cm", "calf_girth_cm",
        )
        widgets = {
            "measured_on": forms.DateInput(attrs={"class": INPUT_CLASS, "type": "date", "dir": "ltr"}),
            "measurement_source": forms.Select(attrs={"class": INPUT_CLASS}),
            "protocol_version": forms.HiddenInput(),
            "protocol_confirmed": forms.CheckboxInput(attrs={"class": "coach-request-checkbox"}),
            "stature_method": forms.Select(attrs={"class": INPUT_CLASS}),
            "weight_method": forms.Select(attrs={"class": INPUT_CLASS}),
            "tape_method": forms.Select(attrs={"class": INPUT_CLASS}),
            "skinfold_method": forms.Select(attrs={"class": INPUT_CLASS}),
            "breadth_method": forms.Select(attrs={"class": INPUT_CLASS}),
            **{name: forms.NumberInput(attrs={"class": INPUT_CLASS, "inputmode": "decimal", "dir": "ltr", "step": "0.1" if name in {"height_cm", "weight_kg"} else "0.01", "min": "0"}) for name in (
                "height_cm", "weight_kg", "triceps_skinfold_mm", "subscapular_skinfold_mm",
                "supraspinale_skinfold_mm", "medial_calf_skinfold_mm", "humerus_breadth_cm",
                "femur_breadth_cm", "flexed_arm_girth_cm", "calf_girth_cm",
            )},
        }

    def __init__(self, *args, **kwargs):
        measurement_date_choices = kwargs.pop("measurement_date_choices", ())
        initial = kwargs.setdefault("initial", {})
        initial.setdefault("measurement_source", "admin")
        initial.setdefault("protocol_version", FORMULA_VERSION)
        super().__init__(*args, **kwargs)
        self.fields["source_measurement_date"].choices = (
            (("", _("انتخاب تاریخ (اختیاری)")),) + tuple(measurement_date_choices)
        )
        self.fields["protocol_version"].initial = FORMULA_VERSION
        self.fields["protocol_confirmed"].help_text = _(
            "پرشدن خودکار فیلدها به‌تنهایی تطابق محل اندازه‌گیری را تأیید نمی‌کند؛ فقط پس از بررسی محل‌ها و ابزارها این گزینه را فعال کنید."
        )
        self.fields["measurement_source"].choices = tuple(
            choice for choice in self.fields["measurement_source"].choices
            if choice[0] in {"admin", "coach"}
        )
        for name, _label in (
            ("height_cm", ""), ("weight_kg", ""), ("triceps_skinfold_mm", ""),
            ("subscapular_skinfold_mm", ""), ("supraspinale_skinfold_mm", ""),
            ("medial_calf_skinfold_mm", ""), ("humerus_breadth_cm", ""),
            ("femur_breadth_cm", ""), ("flexed_arm_girth_cm", ""), ("calf_girth_cm", ""),
        ):
            self.fields[name].required = False
        self.order_fields((
            "measured_on", "source_measurement_date", "measurement_source", "protocol_version",
            "protocol_confirmed", "stature_method", "weight_method", "tape_method",
            "skinfold_method", "breadth_method", "height_cm", "weight_kg",
            "triceps_skinfold_mm", "subscapular_skinfold_mm", "supraspinale_skinfold_mm",
            "medial_calf_skinfold_mm", "humerus_breadth_cm", "femur_breadth_cm",
            "flexed_arm_girth_cm", "calf_girth_cm",
        ))

    def clean_protocol_version(self):
        value = self.cleaned_data.get("protocol_version") or FORMULA_VERSION
        if value != FORMULA_VERSION:
            raise forms.ValidationError(_("نسخهٔ پروتکل پشتیبانی نمی‌شود."))
        return value


STRUCTURED_EXCLUSION_CHOICES = tuple(
    (value, _(label)) for value, label in EXCLUSION_TAG_CHOICES
)

CUISINE_CHOICES = tuple(
    (value, _(label)) for value, label in CUISINE_TAG_CHOICES
)


class ChipSelectMultiple(forms.CheckboxSelectMultiple):
    """Compact multi-select rendered as a responsive chip grid."""

    template_name = "admin_portal/widgets/chip_select_multiple.html"


class ChipMultipleChoiceField(forms.MultipleChoiceField):
    """Multi-select bound to the chip widget that ignores blank posted values."""

    def to_python(self, value):
        if isinstance(value, (list, tuple)):
            value = [item for item in value if str(item).strip()]
        return super().to_python(value)


class PatternChoiceField(forms.ChoiceField):
    """Choice field that also accepts the stored vegetarian/vegan values.

    The web UI only displays the merged ``plant_based`` option, but stored
    preferences and API clients may still send the legacy values.
    """

    def valid_value(self, value):
        if value in PLANT_BASED_STORED_VALUES:
            return True
        return super().valid_value(value)


class NutritionPreferenceProfileForm(forms.ModelForm):
    dietary_pattern = PatternChoiceField(
        required=False,
        label=_("الگوی غذایی"),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )
    preferred_foods = forms.ModelMultipleChoiceField(
        queryset=NutritionFoodItem.objects.filter(is_active=True, is_reviewed=True).order_by("name"),
        required=False,
        label=_("غذاهای ترجیحی از کتابخانه"),
        widget=forms.SelectMultiple(attrs={"class": INPUT_CLASS, "size": 7, "data-food-preference": "preferred"}),
    )
    disliked_food_items = forms.ModelMultipleChoiceField(
        queryset=NutritionFoodItem.objects.filter(is_active=True, is_reviewed=True).order_by("name"),
        required=False,
        label=_("غذاهای ناخوشایند از کتابخانه"),
        widget=forms.SelectMultiple(attrs={"class": INPUT_CLASS, "size": 7, "data-food-preference": "disliked"}),
    )
    structured_exclusions = forms.MultipleChoiceField(
        choices=STRUCTURED_EXCLUSION_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "nutrition-check-chip"}),
        label=_("پرهیزهای ساختاریافته"),
    )
    cuisine_preferences = forms.MultipleChoiceField(
        choices=CUISINE_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "nutrition-check-chip"}),
        label=_("سلیقه‌های آشپزی"),
    )
    plant_based_variant = forms.ChoiceField(
        choices=(("", _("---------")), *PLANT_BASED_VARIANT_CHOICES),
        required=False,
        label=_("نوع گیاه‌خواری/وگان"),
        widget=forms.Select(attrs={"class": INPUT_CLASS, "data-plant-based-variant": ""}),
    )

    class Meta:
        model = NutritionPreferenceProfile
        fields = (
            "goal",
            "energy_goal",
            "dietary_pattern",
            "meals_per_day",
            "snacks_per_day",
            "training_time",
            "fasting_protocol",
            "ketogenic_protocol",
            "preferred_eating_window_start",
            "preferred_eating_window_end",
            "max_prep_minutes",
            "budget_level",
            "food_preferences",
            "disliked_foods",
            "dietary_exclusions",
            "structured_exclusions",
            "cuisine_preferences",
            "preferred_foods",
            "disliked_food_items",
        )
        widgets = {
            "goal": forms.Select(attrs={"class": INPUT_CLASS}),
            "energy_goal": forms.Select(attrs={"class": INPUT_CLASS}),
            "dietary_pattern": forms.Select(attrs={"class": INPUT_CLASS}),
            "meals_per_day": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 2, "max": 6, "dir": "ltr"}),
            "snacks_per_day": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 3, "dir": "ltr"}),
            "training_time": forms.Select(attrs={"class": INPUT_CLASS}),
            "fasting_protocol": forms.Select(attrs={"class": INPUT_CLASS}),
            "ketogenic_protocol": forms.Select(attrs={"class": INPUT_CLASS}),
            "preferred_eating_window_start": forms.TimeInput(attrs={"class": INPUT_CLASS, "type": "time", "dir": "ltr"}),
            "preferred_eating_window_end": forms.TimeInput(attrs={"class": INPUT_CLASS, "type": "time", "dir": "ltr"}),
            "max_prep_minutes": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 10, "max": 120, "step": 5, "dir": "ltr"}),
            "budget_level": forms.Select(attrs={"class": INPUT_CLASS}),
            "food_preferences": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "maxlength": 2000}),
            "disliked_foods": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 2, "maxlength": 2000}),
            "dietary_exclusions": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "maxlength": 2000}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["dietary_pattern"].choices = (
            ("", _("---------")),
            *ui_pattern_choices(),
        )
        if self.instance and self.instance.pk:
            self.fields["structured_exclusions"].initial = self.instance.structured_exclusions_list
            self.fields["cuisine_preferences"].initial = self.instance.cuisine_preferences_list
            ui_pattern, variant = plant_based_form_state(self.instance.dietary_pattern)
            self.initial["dietary_pattern"] = ui_pattern
            self.initial["plant_based_variant"] = variant

    def clean(self):
        cleaned_data = super().clean()
        pattern = cleaned_data.get("dietary_pattern")
        variant = cleaned_data.get("plant_based_variant")
        if pattern == PLANT_BASED_UI_VALUE:
            if variant not in dict(PLANT_BASED_VARIANT_CHOICES):
                self.add_error("plant_based_variant", _("نوع گیاه‌خواری/وگان را انتخاب کنید."))
            else:
                cleaned_data["dietary_pattern"] = variant
        return cleaned_data

    def clean_structured_exclusions(self):
        return list(dict.fromkeys(self.cleaned_data.get("structured_exclusions") or []))

    def clean_cuisine_preferences(self):
        return list(dict.fromkeys(self.cleaned_data.get("cuisine_preferences") or []))


class NutritionFoodItemForm(forms.ModelForm):
    import_token = forms.CharField(required=False, widget=forms.HiddenInput())
    micronutrients = forms.JSONField(required=False, widget=forms.HiddenInput())
    meal_slots = ChipMultipleChoiceField(
        required=False, choices=MEAL_SLOT_CHOICES, label=_("وعده‌های مناسب"),
        help_text=_("هر تیک فقط همان وعده را مجاز می‌کند؛ خالی یعنی بدون وعده."),
        widget=ChipSelectMultiple(),
    )
    dietary_patterns = ChipMultipleChoiceField(
        required=False, choices=DIETARY_PATTERN_TAG_CHOICES, label=_("الگوهای غذایی سازگار"),
        widget=ChipSelectMultiple(),
    )
    goal_tags = ChipMultipleChoiceField(
        required=False, choices=GOAL_TAG_CHOICES, label=_("اهداف سازگار"),
        widget=ChipSelectMultiple(),
    )
    somatotype_tags = ChipMultipleChoiceField(
        required=False, choices=SOMATOTYPE_TAG_CHOICES, label=_("تگ‌های سوماتوتیپ"),
        widget=ChipSelectMultiple(),
    )
    exclusion_tags = ChipMultipleChoiceField(
        required=False, choices=EXCLUSION_TAG_CHOICES, label=_("تگ‌های حساسیت/پرهیز"),
        widget=ChipSelectMultiple(),
    )
    cuisine_tags = ChipMultipleChoiceField(
        required=False, choices=CUISINE_TAG_CHOICES, label=_("سلیقه‌های آشپزی"),
        widget=ChipSelectMultiple(),
    )

    class Meta:
        model = NutritionFoodItem
        fields = (
            "name", "name_en", "category", "plan_role", "cost_tier", "nutrition_basis", "serving_description", "serving_grams", "note", "evidence_sources",
            "calories_kcal", "protein_g", "carbs_g", "fat_g", "fiber_g", "sugar_alcohols_g", "micronutrients",
            "meal_slots", "dietary_patterns", "goal_tags", "somatotype_tags",
            "exclusion_tags", "cuisine_tags",
            "endomorphy_multiplier", "mesomorphy_multiplier", "ectomorphy_multiplier",
            "is_active", "is_reviewed",
        )
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT_CLASS, "maxlength": 120}),
            "name_en": forms.TextInput(attrs={"class": INPUT_CLASS, "maxlength": 120, "dir": "ltr"}),
            "category": forms.Select(attrs={"class": INPUT_CLASS}),
            "plan_role": forms.Select(attrs={"class": INPUT_CLASS}),
            "cost_tier": forms.Select(attrs={"class": INPUT_CLASS}),
            "nutrition_basis": forms.Select(attrs={"class": INPUT_CLASS}),
            "serving_description": forms.TextInput(attrs={"class": INPUT_CLASS, "maxlength": 160}),
            "serving_grams": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "step": "0.1", "dir": "ltr"}),
            "note": forms.TextInput(attrs={"class": INPUT_CLASS, "maxlength": 240}),
            "evidence_sources": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 2, "maxlength": 2000}),
            "calories_kcal": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "step": "0.1", "dir": "ltr"}),
            "protein_g": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "step": "0.1", "dir": "ltr"}),
            "carbs_g": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "step": "0.1", "dir": "ltr"}),
            "fat_g": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "step": "0.1", "dir": "ltr"}),
            "fiber_g": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "step": "0.1", "dir": "ltr"}),
            "sugar_alcohols_g": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "step": "0.01", "dir": "ltr"}),
            "micronutrients": forms.HiddenInput(),
            "endomorphy_multiplier": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": "0.80", "max": "1.20", "step": "0.01", "dir": "ltr"}),
            "mesomorphy_multiplier": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": "0.80", "max": "1.20", "step": "0.01", "dir": "ltr"}),
            "ectomorphy_multiplier": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": "0.80", "max": "1.20", "step": "0.01", "dir": "ltr"}),
            "is_active": forms.CheckboxInput(attrs={"class": "admin-checkbox"}),
            "is_reviewed": forms.CheckboxInput(attrs={"class": "admin-checkbox"}),
        }

    JSON_LIST_FIELDS = ("meal_slots", "dietary_patterns", "goal_tags", "somatotype_tags", "exclusion_tags", "cuisine_tags")

    def __init__(self, *args, **kwargs):
        data = kwargs.get("data", args[0] if args else None)
        if data is not None:
            normalized = data.copy()
            if isinstance(normalized.get("micronutrients"), dict):
                normalized["micronutrients"] = json.dumps(normalized["micronutrients"], ensure_ascii=False)
            if not hasattr(normalized, "getlist"):
                # Plain-dict callers (tests, internal builders) may pass a comma
                # string or a list; a real QueryDict keeps every checked value via
                # getlist and must not be flattened here.
                for name in self.JSON_LIST_FIELDS:
                    value = normalized.get(name)
                    if isinstance(value, str):
                        normalized[name] = [
                            item.strip()
                            for item in value.replace("،", ",").split(",")
                            if item.strip()
                        ]
                    elif isinstance(value, (list, tuple)):
                        normalized[name] = [str(item) for item in value]
            if args:
                args = (normalized,) + args[1:]
            else:
                kwargs["data"] = normalized
        super().__init__(*args, **kwargs)
        for name, label in NutritionFoodItem.MICRONUTRIENT_FIELDS.items():
            if name not in self.fields:
                self.fields[name] = forms.DecimalField(
                    required=False,
                    min_value=0,
                    max_digits=14,
                    decimal_places=4,
                    label=label,
                )
            self.fields[name].label = label
            self.fields[name].widget.attrs.update({"class": INPUT_CLASS, "min": "0", "step": "0.0001", "dir": "ltr"})
            if self.instance and self.instance.pk:
                self.fields[name].initial = (self.instance.micronutrients or {}).get(name, "")
        for name in self.JSON_LIST_FIELDS:
            self.fields[name].help_text = _("یک یا چند مورد را انتخاب کنید.")
            if self.instance and self.instance.pk:
                self.fields[name].initial = list(self.instance.__dict__.get(name) or [])
        for name in ("endomorphy_multiplier", "mesomorphy_multiplier", "ectomorphy_multiplier"):
            self.fields[name].required = False

    def clean(self):
        cleaned = super().clean()
        for name in self.JSON_LIST_FIELDS:
            cleaned[name] = list(dict.fromkeys(cleaned.get(name) or []))
        for name in ("endomorphy_multiplier", "mesomorphy_multiplier", "ectomorphy_multiplier"):
            if cleaned.get(name) in (None, ""):
                cleaned[name] = Decimal("1.00")
        posted_micronutrients = cleaned.get("micronutrients") or {}
        if not isinstance(posted_micronutrients, dict):
            self.add_error("micronutrients", _("ساختار ریزمغذی‌ها معتبر نیست."))
            posted_micronutrients = {}
        allowed_micronutrients = set(NutritionFoodItem.MICRONUTRIENT_FIELDS)
        if set(posted_micronutrients) - allowed_micronutrients:
            self.add_error("micronutrients", _("کلید ریزمغذی پشتیبانی نمی‌شود."))
        micros = {}
        visible_fields_posted = any(name in self.data for name in allowed_micronutrients)
        if visible_fields_posted:
            for name in allowed_micronutrients:
                value = cleaned.get(name)
                if value is not None:
                    micros[name] = format(value, "f")
        else:
            for name, value in posted_micronutrients.items():
                try:
                    number = Decimal(str(value))
                except (InvalidOperation, TypeError, ValueError):
                    self.add_error("micronutrients", _("مقدار ریزمغذی باید عددی باشد."))
                    continue
                if number < 0:
                    self.add_error("micronutrients", _("مقدار ریزمغذی نمی‌تواند منفی باشد."))
                    continue
                micros[name] = format(number, "f")
        cleaned["micronutrients"] = micros
        sugar_alcohols = cleaned.get("sugar_alcohols_g")
        if sugar_alcohols is not None and (
            Decimal(str(cleaned.get("fiber_g") or 0)) + sugar_alcohols
        ) > Decimal(str(cleaned.get("carbs_g") or 0)):
            self.add_error("sugar_alcohols_g", _("مجموع فیبر و الکل‌های قندی نباید از کربوهیدرات کل بیشتر باشد."))
        if (
            cleaned.get("is_reviewed")
            and not cleaned.get("import_token")
            and not (cleaned.get("evidence_sources") or "").strip()
        ):
            self.add_error("evidence_sources", _("برای بازبینی غذا، منبع یا شناسهٔ داده را ثبت کنید."))
        return cleaned


class NutritionPlanMetaForm(forms.Form):
    ketogenic_protocol = forms.ChoiceField(
        choices=NutritionRecommendationPlan.KetogenicProtocol.choices,
        required=False,
        label=_("پروتکل کتوژنیک برنامه"),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )
    fasting_protocol = forms.ChoiceField(
        choices=NutritionRecommendationPlan.FastingProtocol.choices,
        required=False,
        label=_("فستینگ زمان‌محدود تأییدشده"),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )
    eating_window_start = forms.TimeField(
        required=False,
        label=_("شروع پنجرهٔ غذا"),
        widget=forms.TimeInput(attrs={"class": INPUT_CLASS, "type": "time", "dir": "ltr"}),
    )
    eating_window_end = forms.TimeField(
        required=False,
        label=_("پایان پنجرهٔ غذا"),
        widget=forms.TimeInput(attrs={"class": INPUT_CLASS, "type": "time", "dir": "ltr"}),
    )
    workout_time = forms.TimeField(
        required=False,
        label=_("زمان تمرین (اختیاری)"),
        widget=forms.TimeInput(attrs={"class": INPUT_CLASS, "type": "time", "dir": "ltr"}),
    )
    title = forms.CharField(
        max_length=160,
        label=_("عنوان برنامه"),
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "maxlength": 160}),
    )
    athlete_note = forms.CharField(
        required=False,
        label=_("یادداشت برای ورزشکار"),
        widget=forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "maxlength": 2000}),
    )
    internal_note = forms.CharField(
        required=False,
        label=_("یادداشت داخلی (فقط مربی/ادمین)"),
        widget=forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "maxlength": 2000}),
    )
    valid_from = JalaliDateField(
        required=False,
        label=_("معتبر از"),
        widget=_jalali_date_widget(),
    )
    valid_to = JalaliDateField(
        required=False,
        label=_("معتبر تا"),
        widget=_jalali_date_widget(),
    )

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("valid_from")
        end = cleaned.get("valid_to")
        if start and end and end < start:
            self.add_error("valid_to", _("تاریخ پایان نباید قبل از تاریخ شروع باشد."))
        from account.domain.nutrition_timing import validate_fasting_window

        error = validate_fasting_window(
            cleaned.get("fasting_protocol") or "",
            cleaned.get("eating_window_start"),
            cleaned.get("eating_window_end"),
        )
        if error == "window_without_protocol":
            self.add_error("fasting_protocol", _("برای ساعت پنجرهٔ غذا، پروتکل فستینگ انتخاب کنید."))
        elif error == "missing_window":
            self.add_error("eating_window_start", _("برای برنامهٔ فستینگ، ساعت شروع و پایان را وارد کنید."))
        elif error == "duration_mismatch":
            self.add_error("eating_window_end", _("فاصلهٔ ساعت‌ها با پروتکل فستینگ هماهنگ نیست."))
        elif error:
            self.add_error("fasting_protocol", _("پروتکل فستینگ معتبر نیست."))
        return cleaned


class SupplementCatalogItemForm(forms.ModelForm):
    class Meta:
        model = SupplementCatalogItem
        fields = (
            "name", "name_en", "active_ingredient", "category", "use_family", "ais_group", "form", "dietary_compatibility",
            "ketogenic_compatibility", "serving_description", "net_carbs_g_per_serving",
            "evidence_level", "evidence_summary", "evidence_sources", "safety_notes",
            "contraindications", "drug_interactions", "product_verification",
            "is_active", "is_reviewed",
        )
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT_CLASS, "maxlength": 120}),
            "name_en": forms.TextInput(attrs={"class": INPUT_CLASS, "maxlength": 120, "dir": "ltr"}),
            "active_ingredient": forms.TextInput(attrs={"class": INPUT_CLASS, "maxlength": 120}),
            "category": forms.Select(attrs={"class": INPUT_CLASS}),
            "use_family": forms.Select(attrs={"class": INPUT_CLASS}),
            "ais_group": forms.Select(attrs={"class": INPUT_CLASS}),
            "form": forms.Select(attrs={"class": INPUT_CLASS}),
            "dietary_compatibility": forms.Select(attrs={"class": INPUT_CLASS}),
            "ketogenic_compatibility": forms.Select(attrs={"class": INPUT_CLASS}),
            "serving_description": forms.TextInput(attrs={"class": INPUT_CLASS, "maxlength": 120}),
            "net_carbs_g_per_serving": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "step": "0.01", "dir": "ltr"}),
            "evidence_level": forms.Select(attrs={"class": INPUT_CLASS}),
            "evidence_summary": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "maxlength": 3000}),
            "evidence_sources": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "maxlength": 3000}),
            "safety_notes": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "maxlength": 3000}),
            "contraindications": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "maxlength": 3000}),
            "drug_interactions": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "maxlength": 3000}),
            "product_verification": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "maxlength": 3000}),
            "is_active": forms.CheckboxInput(attrs={"class": "admin-checkbox"}),
            "is_reviewed": forms.CheckboxInput(attrs={"class": "admin-checkbox"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["ketogenic_compatibility"].required = False

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("ketogenic_compatibility"):
            cleaned["ketogenic_compatibility"] = SupplementCatalogItem.KetogenicCompatibility.UNKNOWN
        if cleaned.get("is_reviewed"):
            required_review_fields = (
                ("evidence_summary", _("برای تأیید علمی، خلاصهٔ شواهد را ثبت کنید.")),
                ("evidence_sources", _("برای تأیید علمی، منبع یا ارجاع ثبت کنید.")),
                ("safety_notes", _("برای تأیید علمی، هشدارها و ملاحظات ایمنی را ثبت کنید.")),
                ("contraindications", _("موارد منع مصرف را ثبت کنید؛ در صورت نبود مورد، «ندارد» بنویسید.")),
                ("drug_interactions", _("تداخل دارویی را ثبت کنید؛ در صورت نبود مورد، «ندارد» بنویسید.")),
                ("product_verification", _("راستی‌آزمایی محصول یا روش تأیید برند را ثبت کنید.")),
            )
            for field, message in required_review_fields:
                if not (cleaned.get(field) or "").strip():
                    self.add_error(field, message)
        return cleaned


class SupplementRecommendationRuleForm(forms.ModelForm):
    class Meta:
        model = SupplementRecommendationRule
        fields = (
            "goal", "dose_min", "dose_max", "suggested_dose", "dose_unit", "frequency",
            "timing", "rationale", "duration", "monitoring_notes", "age_min", "age_max", "requires_human_review",
            "is_auto_suggested", "is_active",
        )
        widgets = {
            "goal": forms.Select(attrs={"class": INPUT_CLASS}),
            "dose_min": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": "0.001", "step": "0.001", "dir": "ltr"}),
            "dose_max": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": "0.001", "step": "0.001", "dir": "ltr"}),
            "suggested_dose": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": "0.001", "step": "0.001", "dir": "ltr"}),
            "dose_unit": forms.Select(attrs={"class": INPUT_CLASS}),
            "frequency": forms.TextInput(attrs={"class": INPUT_CLASS, "maxlength": 120}),
            "timing": forms.TextInput(attrs={"class": INPUT_CLASS, "maxlength": 120}),
            "rationale": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "maxlength": 3000}),
            "duration": forms.TextInput(attrs={"class": INPUT_CLASS, "maxlength": 120}),
            "monitoring_notes": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "maxlength": 3000}),
            "age_min": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 120, "dir": "ltr"}),
            "age_max": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 120, "dir": "ltr"}),
            "requires_human_review": forms.CheckboxInput(attrs={"class": "admin-checkbox"}),
            "is_auto_suggested": forms.CheckboxInput(attrs={"class": "admin-checkbox"}),
            "is_active": forms.CheckboxInput(attrs={"class": "admin-checkbox"}),
        }

    def __init__(self, *args, supplement=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.supplement = supplement or getattr(self.instance, "supplement", None)
        if self.supplement and self.supplement.ais_group != SupplementCatalogItem.AISGroup.A:
            self.fields["is_auto_suggested"].initial = False

    def clean_is_auto_suggested(self):
        enabled = self.cleaned_data.get("is_auto_suggested")
        if enabled and self.supplement and self.supplement.ais_group != SupplementCatalogItem.AISGroup.A:
            raise forms.ValidationError(_("پیشنهاد خودکار فقط برای مکمل‌های گروه A مجاز است."))
        return enabled


class AdminClientMediaForm(forms.ModelForm):
    class Meta:
        model = ClientMedia
        fields = ("image", "video")
        widgets = {
            "image": forms.ClearableFileInput(attrs={"class": INPUT_CLASS}),
            "video": forms.ClearableFileInput(attrs={"class": INPUT_CLASS}),
        }

    def clean_image(self):
        return validate_image_upload(self.cleaned_data.get("image"))

    def clean_video(self):
        return validate_video_upload(self.cleaned_data.get("video"))


class AdminClientDocumentForm(forms.ModelForm):
    access_type = forms.MultipleChoiceField(
        choices=(("paid", _("پرداخت شده — دانلود بدون هزینه")), ("unpaid", _("پرداخت نشده — نیازمند پرداخت"))),
        required=False,
        label=_("نوع دسترسی"),
        widget=forms.CheckboxSelectMultiple(attrs={"class": "admin-access-checkboxes"}),
    )
    class Meta:
        model = ClientDocument
        fields = ("title", "file", "price")
        widgets = {
            "title": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("مثلاً: برنامه تمرینی هفته ۱")}),
            "file": forms.ClearableFileInput(attrs={"class": INPUT_CLASS}),
            "price": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "step": 1, "inputmode": "numeric", "dir": "ltr"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["price"].required = False
        if self.instance and self.instance.pk:
            self.fields["access_type"].initial = ["paid" if self.instance.requires_payment else "unpaid"]
        else:
            self.fields["access_type"].initial = ["paid"]

    def clean_file(self):
        return validate_pdf_upload(self.cleaned_data.get("file"))

    def clean(self):
        cleaned = super().clean()
        # Preserve the legacy upload behavior when older clients submit without
        # the new access selector: those files were free to download.
        access_types = cleaned.get("access_type") or ["paid"]
        if len(access_types) != 1:
            self.add_error("access_type", _("فقط یکی از گزینه‌های پرداختی یا رایگان را انتخاب کنید."))
        cleaned["access_type"] = access_types
        if access_types == ["unpaid"] and not cleaned.get("price"):
            self.add_error("price", _("برای فایل پولی مبلغ را وارد کنید."))
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.requires_payment = "unpaid" in self.cleaned_data.get("access_type", [])
        if not instance.requires_payment:
            instance.price = 0
        if commit:
            instance.save()
        return instance


class AdminRoleToggleForm(forms.Form):
    is_admin = forms.BooleanField(required=False, label=_("نقش ادمین"))


class AdminCoachRoleToggleForm(forms.Form):
    is_coach = forms.BooleanField(required=False, label=_("نقش مربی"))
    subscription_plan = forms.ModelChoiceField(
        queryset=CoachSubscriptionPlan.objects.filter(is_active=True), required=False, label=_("بسته رایگان مربی")
    )
    grant_reason = forms.CharField(required=False, label=_("دلیل اعطای رایگان"), max_length=300)


class AdminBulkCoachAssignForm(forms.Form):
    coach = forms.ModelChoiceField(
        queryset=User.objects.filter(Q(is_admin=True) | Q(is_coach=True), is_active=True).order_by("fullname"),
        required=True,
        label=_("مربی"),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )


class AdminUserCoachForm(forms.Form):
    coach = forms.ModelChoiceField(
        queryset=User.objects.filter(Q(is_admin=True) | Q(is_coach=True), is_active=True).order_by("fullname"),
        required=False,
        label=_("مربی"),
        empty_label=_("بدون مربی"),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )


class AdminRoleSetForm(forms.Form):
    """Assign one of the three portal roles in a single action."""

    role = forms.ChoiceField(
        choices=User.Role.choices,
        label=_("نقش کاربر"),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )
    subscription_plan = forms.ModelChoiceField(
        queryset=CoachSubscriptionPlan.objects.filter(is_active=True),
        required=False,
        label=_("بسته رایگان مربی (برای اعطای نقش مربی)"),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )
    grant_reason = forms.CharField(
        required=False,
        label=_("دلیل اعطای رایگان پنل"),
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "maxlength": 300}),
    )


class CoachSubscriptionPlanForm(forms.ModelForm):
    class Meta:
        model = CoachSubscriptionPlan
        fields = (
            "name",
            "description",
            "price_toman",
            "duration_months",
            "includes_blog",
            "includes_movement_suggestions",
            "includes_auto_workout",
            "includes_auto_nutrition",
            "is_active",
            "sort_order",
        )
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "description": forms.Textarea(attrs={"class": INPUT_CLASS + " h-auto min-h-[100px] py-3", "rows": 3}),
            "price_toman": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 10000, "step": 1000}),
            "duration_months": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "max": 36}),
            "sort_order": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0}),
        }

    def clean_price_toman(self):
        value = self.cleaned_data["price_toman"]
        if value < 10000:
            raise forms.ValidationError(_("قیمت باید حداقل ۱۰٬۰۰۰ تومان باشد."))
        return value


class CoachSubscriptionGrantForm(forms.Form):
    plan = forms.ModelChoiceField(
        queryset=CoachSubscriptionPlan.objects.filter(is_active=True),
        label=_("مدت و سطح دسترسی"),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )
    reason = forms.CharField(
        label=_("دلیل اعطای رایگان"),
        widget=forms.Textarea(attrs={"class": INPUT_CLASS + " h-auto min-h-[100px] py-3", "rows": 3}),
    )


class AdminReviewForm(forms.Form):
    """Shared approve/reject payload for coach applications and exercise suggestions."""

    action = forms.ChoiceField(
        choices=(("approve", _("تایید")), ("reject", _("رد"))),
        label=_("عملیات"),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )
    reason = forms.CharField(
        required=False,
        label=_("دلیل رد"),
        widget=forms.Textarea(
            attrs={"class": INPUT_CLASS + " h-auto min-h-[110px] py-4", "rows": 3}
        ),
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("action") == "reject" and not (cleaned.get("reason") or "").strip():
            self.add_error("reason", _("برای رد کردن، وارد کردن دلیل الزامی است."))
        return cleaned


class AdminCoachApplicationReviewForm(AdminReviewForm):
    pass


class AdminExerciseSuggestionReviewForm(AdminReviewForm):
    pass


class LibrarySearchForm(forms.Form):
    query = forms.CharField(
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": INPUT_CLASS,
                "placeholder": _("نام را وارد کنید"),
            }
        ),
    )


class MuscleForm(forms.ModelForm):
    class Meta:
        model = Muscle
        fields = ("name", "name_en", "origin", "insertion", "nerve", "function_note", "image")
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("نام عضله")}),
            "name_en": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("نام انگلیسی عضله"), "dir": "ltr"}),
            "origin": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 2}),
            "insertion": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 2}),
            "nerve": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "function_note": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 2}),
            "image": forms.ClearableFileInput(attrs={"class": INPUT_CLASS}),
        }

    def clean_image(self):
        uploaded_file = self.cleaned_data.get("image")
        return validate_image_upload(uploaded_file) if isinstance(uploaded_file, UploadedFile) else uploaded_file


class LookupCatalogModelForm(forms.ModelForm):
    class Meta:
        pass

    def clean_method(self):
        return self.cleaned_data.get("method") or ExerciseTrainingMethod.NORMAL

    def clean(self):
        cleaned = super().clean()
        model = self._meta.model
        if model is ExerciseSetType and "set_count" in cleaned:
            if parse_set_prescription(cleaned["set_count"]) is None:
                self.add_error(
                    "set_count",
                    _("تعداد ست را به‌صورت عدد مثبت یا بازهٔ صعودی مانند ۲ یا ۲-۳ وارد کنید."),
                )
        elif model is ExerciseRepetitionType and "reps" in cleaned:
            method = cleaned.get("method") or ExerciseTrainingMethod.NORMAL
            if not is_valid_repetition_prescription(cleaned["reps"], method, cleaned.get("goal", "")):
                self.add_error(
                    "reps",
                    _(
                        "الگوی تکرار با روش انتخاب‌شده سازگار نیست: Pyramid و Reverse Pyramid به ۴ تا ۱۰ عدد با . یا +، "
                        "Low To High به ۳ تا ۱۰ عدد نزولی و High To Low به ۳ تا ۱۰ عدد صعودی با +، "
                        "Drop Set به ۲ یا ۳ عدد با < یا >، "
                        "و 21 Reps دقیقاً به ۷+۷+۷ نیاز دارد. برای روش معمولی بازه‌ای مانند ۶-۱۲ وارد کنید؛ "
                        "برای هدف هوازی مدت را مانند ۱۵ دقیقه یا ۴۵ ثانیه بنویسید."
                    ),
                )
        return cleaned


class RepetitionLookupCatalogModelForm(LookupCatalogModelForm):
    reps = forms.CharField(
        max_length=100,
        label=_("تعداد تکرار"),
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "dir": "ltr"}),
    )

    def clean_reps(self):
        value = self.cleaned_data["reps"]
        return re.sub(r"\s*([.+<>])\s*", r"\1", value)


def build_lookup_form(model, *, fields=("name", "name_en"), data=None, instance=None):
    widgets = {
        field: forms.TextInput(
            attrs={
                "class": INPUT_CLASS,
                **(
                    {"dir": "ltr"}
                    if field.endswith("_en") or (model is ExerciseRepetitionType and field == "reps")
                    else {}
                ),
            }
        )
        for field in fields
    }
    if model is ExerciseEquipmentType and "load_increment_kg" in fields:
        widgets["load_increment_kg"] = forms.NumberInput(
            attrs={"class": INPUT_CLASS, "min": "0.01", "step": "0.25", "dir": "ltr"}
        )
    if model in {ExerciseSetType, ExerciseRepetitionType, ExerciseRestType}:
        widgets["method"] = forms.Select(attrs={"class": INPUT_CLASS})
    if model is ExerciseRepetitionType:
        base_form = RepetitionLookupCatalogModelForm
    elif model in {ExerciseSetType, ExerciseRestType}:
        base_form = LookupCatalogModelForm
    else:
        base_form = forms.ModelForm
    form_class = forms.modelform_factory(model, form=base_form, fields=fields, widgets=widgets)
    form = form_class(data, instance=instance)
    if model in {ExerciseSetType, ExerciseRepetitionType, ExerciseRestType}:
        form.fields["method"].required = False
        goal_choices = [("", _("بدون هدف؛ فقط برای سازگاری با نسخه‌های قدیمی"))]
        goal_choices.extend(ExerciseGoalService.choices())
        existing_goal = canonical_goal_key(getattr(instance, "goal", "") or "")
        if existing_goal and existing_goal not in {value for value, _label in goal_choices}:
            goal_choices.append((existing_goal, existing_goal))
        form.fields["goal"] = forms.ChoiceField(
            choices=goal_choices,
            required=False,
            initial="general",
            label=_("هدف برنامه"),
            widget=forms.Select(attrs={"class": INPUT_CLASS}),
            help_text=_(
                "برای برنامه‌ریزی خودکار، هدف باید با هدف انتخاب‌شده در فرم برنامه‌ریزی یکسان باشد."
            ),
        )
        form.fields["method"].help_text = _(
            "برای هر ترکیب هدف و روش، کتابخانه باید حداقل یک ست، یک تکرار و یک استراحت داشته باشد."
        )
    if model is ExerciseSetType:
        form.fields["set_count"].help_text = _(
            "عدد ست کاری یا بازهٔ صعودی وارد کنید. برای قدرت، ۲ تا ۳ ست در هر حرکت نقطهٔ شروع مناسبی است؛ "
            "حجم عضله را با مجموع ست‌های هفتگی بسنجید، نه فقط یک حرکت."
        )
    if model is ExerciseRepetitionType:
        repetition_help_texts = {
            ExerciseTrainingMethod.NORMAL: _(
                "بازهٔ صعودی مانند ۶-۱۲ وارد کنید؛ برای هدف هوازی مدت را مانند ۱۵ دقیقه یا ۴۵ ثانیه بنویسید."
            ),
            ExerciseTrainingMethod.PYRAMID: _(
                "۴ تا ۱۰ عدد با نقطه یا + وارد کنید؛ نمونه: ۵.۱۰.۱۵.۱۰.۵."
            ),
            ExerciseTrainingMethod.REVERSE_PYRAMID: _(
                "۴ تا ۱۰ عدد با نقطه یا + وارد کنید؛ نمونه: ۱۵.۱۰.۵.۱۰.۱۵."
            ),
            ExerciseTrainingMethod.LOW_TO_HIGH: _(
                "۳ تا ۱۰ عدد نزولی با + وارد کنید؛ نمونه: ۱۵+۱۰+۶+۴."
            ),
            ExerciseTrainingMethod.HIGH_TO_LOW: _(
                "۳ تا ۱۰ عدد صعودی با + وارد کنید؛ نمونه: ۱+۳+۵+۷."
            ),
            ExerciseTrainingMethod.DROP_SET: _(
                "۲ یا ۳ عدد با < یا > جدا کنید؛ نمونه: ۵>۸."
            ),
            ExerciseTrainingMethod.TWENTY_ONE_REPS: _(
                "دقیقاً ۷+۷+۷ وارد کنید."
            ),
        }
        form.fields["reps"].help_text = repetition_help_texts[ExerciseTrainingMethod.NORMAL]
        form.fields["method"].widget.attrs["data-repetition-help"] = json.dumps(
            {method: str(help_text) for method, help_text in repetition_help_texts.items()},
            ensure_ascii=False,
        )
    if model is ExerciseRestType:
        form.fields["rest_time"].help_text = _(
            "زمان را برحسب ثانیه ثبت کنید؛ برای نمونه ۶۰ یا ۶۰-۹۰ ثانیه."
        )
    return form


class ExerciseBodyPartForm(forms.ModelForm):
    class Meta:
        model = ExerciseBodyPart
        fields = ("name", "name_en", "parent")
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "name_en": forms.TextInput(attrs={"class": INPUT_CLASS, "dir": "ltr"}),
            "parent": forms.Select(attrs={"class": INPUT_CLASS}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        roots = ExerciseBodyPart.objects.filter(parent__isnull=True).exclude(name_en="Needs Review").order_by("name")
        self.fields["parent"].queryset = roots.exclude(pk=self.instance.pk) if self.instance.pk else roots
        self.fields["parent"].required = False
        self.fields["parent"].label = _("دستهٔ اصلی")
        self.fields["parent"].help_text = _("خالی بگذارید تا این مورد دستهٔ اصلی باشد.")

    def clean(self):
        return super().clean()


class ExerciseForm(forms.ModelForm):
    importance_factor = forms.TypedChoiceField(
        choices=[(value, str(value)) for value in range(1, 6)],
        coerce=int,
        label=_("ضریب اهمیت (۱ تا ۵)"),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )
    class Meta:
        model = Exercise
        fields = (
            "name",
            "name_en",
            "primary_muscle",
            "secondary_muscle",
            "body_part",
            "movement_type",
            "joint_type",
            "power_type",
            "difficulty_level",
            "sport_type",
            "importance_factor",
            "equipment_type",
            "required_equipment_types",
            "movement_features",
            "excluded_abnormalities",
            "discouraged_abnormalities",
            "suitable_abnormalities",
            "execution_equipment_type",
            "pressure_type",
            "description",
            "media",
            "video_1",
            "video_2",
            "video_3",
        )
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("نام حرکت")}),
            "name_en": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("نام انگلیسی حرکت"), "dir": "ltr"}),
            "primary_muscle": forms.Select(attrs={"class": INPUT_CLASS}),
            "secondary_muscle": forms.Select(attrs={"class": INPUT_CLASS}),
            "body_part": forms.Select(attrs={"class": INPUT_CLASS}),
            "movement_type": forms.Select(attrs={"class": INPUT_CLASS}),
            "joint_type": forms.Select(attrs={"class": INPUT_CLASS}),
            "power_type": forms.Select(attrs={"class": INPUT_CLASS}),
            "difficulty_level": forms.Select(attrs={"class": INPUT_CLASS}),
            "sport_type": forms.Select(attrs={"class": INPUT_CLASS}),
            "equipment_type": forms.Select(attrs={"class": INPUT_CLASS}),
            "required_equipment_types": forms.SelectMultiple(attrs={"class": INPUT_CLASS, "size": 5}),
            "movement_features": forms.SelectMultiple(attrs={"class": INPUT_CLASS, "size": 5}),
            "excluded_abnormalities": forms.SelectMultiple(attrs={"class": INPUT_CLASS, "size": 5}),
            "discouraged_abnormalities": forms.SelectMultiple(attrs={"class": INPUT_CLASS, "size": 5}),
            "suitable_abnormalities": forms.SelectMultiple(attrs={"class": INPUT_CLASS, "size": 5}),
            "execution_equipment_type": forms.Select(attrs={"class": INPUT_CLASS}),
            "pressure_type": forms.Select(attrs={"class": INPUT_CLASS}),
            "description": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "placeholder": _("توضیحات حرکت")}),
            "media": forms.ClearableFileInput(
                attrs={"class": INPUT_CLASS, "accept": "image/*,video/*"}
            ),
            "video_1": forms.ClearableFileInput(
                attrs={"class": INPUT_CLASS, "accept": "video/*"}
            ),
            "video_2": forms.ClearableFileInput(
                attrs={"class": INPUT_CLASS, "accept": "video/*"}
            ),
            "video_3": forms.ClearableFileInput(
                attrs={"class": INPUT_CLASS, "accept": "video/*"}
            ),
        }
        labels = {
            "excluded_abnormalities": _("نامناسب برای"),
            "discouraged_abnormalities": _("نامطلوب برای (کاهش اولویت، با امکان انتخاب)"),
            "suitable_abnormalities": _("مناسب برای"),
            "media": _("تصویر یا ویدیوی قدیمی"),
            "video_1": _("ویدیوی ۱"),
            "video_2": _("ویدیوی ۲"),
            "video_3": _("ویدیوی ۳"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["body_part"].queryset = ExerciseBodyPart.objects.filter(
            parent__isnull=False
        ).exclude(parent__name_en="Needs Review").select_related("parent").order_by("parent__name", "name")
        self.fields["body_part"].label_from_instance = lambda item: f"{item.parent.name} › {item.name}"
        self.fields["body_part"].help_text = _("زیرمجموعهٔ دقیق حرکت را انتخاب کنید.")
        self.fields["difficulty_level"].required = True
        self.fields["difficulty_level"].queryset = ExerciseDifficultyLevel.objects.order_by("sort_order", "pk")
        self.fields["sport_type"].required = True
        self.fields["sport_type"].queryset = ExerciseSportType.objects.order_by("name")
        self.fields["importance_factor"].initial = 3
        self.fields["excluded_abnormalities"].queryset = ExerciseAbnormalityType.objects.order_by("name")
        self.fields["suitable_abnormalities"].queryset = ExerciseAbnormalityType.objects.order_by("name")
        self.fields["secondary_muscle"].required = False
        self.fields["secondary_muscle"].empty_label = _("بدون عضله فرعی")
        self.fields["pressure_type"].required = False
        self.fields["pressure_type"].empty_label = _("نامشخص")
        self.fields["execution_equipment_type"].required = False
        self.fields["execution_equipment_type"].empty_label = _("نامشخص")
        self.fields["required_equipment_types"].queryset = ExerciseEquipmentType.objects.order_by("name")
        self.fields["movement_features"].queryset = ExerciseMovementFeature.objects.order_by("name")

    def clean(self):
        cleaned = super().clean()
        unsuitable = set(cleaned.get("excluded_abnormalities", []))
        suitable = set(cleaned.get("suitable_abnormalities", []))
        overlap = unsuitable & suitable
        if overlap:
            message = _("یک ناهنجاری را نمی‌توان هم‌زمان مناسب و نامناسب ثبت کرد.")
            self.add_error("suitable_abnormalities", message)
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        if (
            instance.body_part_id
            and instance.body_part.parent_id
            and instance.body_part.parent.name_en != "Needs Review"
        ):
            instance.body_part_needs_review = False
        if commit:
            instance.save()
            self.save_m2m()
        return instance

    def clean_media(self):
        uploaded_file = self.cleaned_data.get("media")
        return validate_media_upload(uploaded_file) if isinstance(uploaded_file, UploadedFile) else uploaded_file

    def clean_video_1(self):
        uploaded_file = self.cleaned_data.get("video_1")
        return validate_video_upload(uploaded_file) if isinstance(uploaded_file, UploadedFile) else uploaded_file

    def clean_video_2(self):
        uploaded_file = self.cleaned_data.get("video_2")
        return validate_video_upload(uploaded_file) if isinstance(uploaded_file, UploadedFile) else uploaded_file

    def clean_video_3(self):
        uploaded_file = self.cleaned_data.get("video_3")
        return validate_video_upload(uploaded_file) if isinstance(uploaded_file, UploadedFile) else uploaded_file


class ExerciseMovementFeatureForm(forms.ModelForm):
    match_terms = forms.CharField(
        required=False,
        label=_("کلیدواژه‌های تشخیص خودکار"),
        help_text=_("هر عبارت را در یک خط بنویسید؛ نام فارسی و انگلیسی حرکت با این عبارت‌ها بررسی می‌شود."),
        widget=forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 5, "dir": "auto"}),
    )

    class Meta:
        model = ExerciseMovementFeature
        fields = ("code", "name", "name_en", "match_terms", "enforces_repetition_cap", "is_active")
        widgets = {
            "code": forms.TextInput(attrs={"class": INPUT_CLASS, "dir": "ltr"}),
            "name": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "name_en": forms.TextInput(attrs={"class": INPUT_CLASS, "dir": "ltr"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.initial["match_terms"] = "\n".join(self.instance.match_terms or [])

    def clean_match_terms(self):
        return list(dict.fromkeys(
            value.strip()
            for value in self.cleaned_data.get("match_terms", "").splitlines()
            if value.strip()
        ))


class AgeTrainingRuleForm(forms.ModelForm):
    goal = forms.ChoiceField(
        required=False,
        label=_("هدف تمرین"),
        choices=(),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )

    class Meta:
        model = AgeTrainingRule
        fields = (
            "age_group", "rule_version", "age_min", "age_max", "goal", "method", "experience_band", "readiness_band",
            "sets_min", "sets_max", "reps_min", "reps_max", "rest_seconds_min", "rest_seconds_max",
            "target_rpe", "target_rir", "selection_reason", "review_warning", "is_active",
        )
        widgets = {
            "age_group": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "rule_version": forms.TextInput(attrs={"class": INPUT_CLASS, "dir": "ltr"}),
            "age_min": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "dir": "ltr"}),
            "age_max": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "dir": "ltr"}),
            "method": forms.Select(attrs={"class": INPUT_CLASS}),
            "experience_band": forms.Select(attrs={"class": INPUT_CLASS}),
            "readiness_band": forms.Select(attrs={"class": INPUT_CLASS}),
            "sets_min": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "dir": "ltr"}),
            "sets_max": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "dir": "ltr"}),
            "reps_min": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "dir": "ltr"}),
            "reps_max": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "dir": "ltr"}),
            "rest_seconds_min": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "dir": "ltr"}),
            "rest_seconds_max": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "dir": "ltr"}),
            "target_rpe": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "max": 10, "dir": "ltr"}),
            "target_rir": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 10, "dir": "ltr"}),
            "selection_reason": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "review_warning": forms.TextInput(attrs={"class": INPUT_CLASS}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        goals = [(item.name_en, item.name) for item in ExerciseGoal.objects.order_by("name")]
        self.fields["goal"].choices = [("", _("همهٔ هدف‌ها")), *goals]
        self.fields["target_rpe"].help_text = _("RPE از ۱ تا ۱۰ است؛ عدد کمتر یعنی تلاش سبک‌تر و تکرار باقیماندهٔ بیشتر.")
        self.fields["target_rir"].help_text = _("RIR یعنی تعداد تکرارهای باکیفیتی که در پایان ست باقی می‌ماند.")


class SomatotypeTrainingRuleForm(forms.ModelForm):
    goal = forms.ChoiceField(
        required=False,
        label=_("هدف تمرین"),
        choices=(),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )

    class Meta:
        model = SomatotypeTrainingRule
        fields = (
            "somatotype", "rule_version", "goal", "method", "experience_band",
            "sets_min", "sets_max", "reps_min", "reps_max",
            "rest_seconds_min", "rest_seconds_max", "target_rpe", "target_rir",
            "session_duration_max_minutes", "deload_cycle_weeks", "allow_advanced_methods",
            "recommended_sessions_min", "recommended_sessions_max",
            "recommended_cardio_sessions", "compound_ratio",
            "selection_reason", "review_warning", "is_active",
        )
        widgets = {
            "somatotype": forms.Select(attrs={"class": INPUT_CLASS}),
            "rule_version": forms.TextInput(attrs={"class": INPUT_CLASS, "dir": "ltr"}),
            "method": forms.Select(attrs={"class": INPUT_CLASS}),
            "experience_band": forms.Select(attrs={"class": INPUT_CLASS}),
            "sets_min": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "dir": "ltr"}),
            "sets_max": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "dir": "ltr"}),
            "reps_min": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "dir": "ltr"}),
            "reps_max": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "dir": "ltr"}),
            "rest_seconds_min": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "dir": "ltr"}),
            "rest_seconds_max": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "dir": "ltr"}),
            "target_rpe": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "max": 10, "dir": "ltr"}),
            "target_rir": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 10, "dir": "ltr"}),
            "session_duration_max_minutes": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 15, "max": 180, "dir": "ltr"}),
            "deload_cycle_weeks": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "max": 16, "dir": "ltr"}),
            "recommended_sessions_min": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "max": 7, "dir": "ltr"}),
            "recommended_sessions_max": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "max": 7, "dir": "ltr"}),
            "recommended_cardio_sessions": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 7, "dir": "ltr"}),
            "compound_ratio": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 100, "dir": "ltr"}),
            "selection_reason": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "review_warning": forms.TextInput(attrs={"class": INPUT_CLASS}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        goals = [(item.name_en, item.name) for item in ExerciseGoal.objects.order_by("name")]
        self.fields["goal"].choices = [("", _("همهٔ هدف‌ها")), *goals]
        self.fields["target_rpe"].help_text = _("RPE از ۱ تا ۱۰ است؛ عدد کمتر یعنی تلاش سبک‌تر.")
        self.fields["target_rir"].help_text = _("RIR یعنی تعداد تکرارهای باکیفیتی که در پایان ست باقی می‌ماند.")
        self.fields["allow_advanced_methods"].help_text = _(
            "اگر خاموش باشد، تکنیک‌هایی مثل دراپ‌ست و سوپرست به روش معمولی تنزل می‌یابند."
        )


class CardioExerciseForm(forms.ModelForm):
    class Meta:
        model = CardioExercise
        fields = ("name", "name_en", "performance_type", "required_equipment_types", "image")
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("نام حرکت")} ),
            "name_en": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("نام انگلیسی حرکت"), "dir": "ltr"}),
            "performance_type": forms.Select(attrs={"class": INPUT_CLASS}),
            "required_equipment_types": forms.SelectMultiple(attrs={"class": INPUT_CLASS, "size": 5}),
            "image": forms.ClearableFileInput(attrs={"class": INPUT_CLASS, "accept": "image/*"}),
        }
        labels = {"image": _("تصویر حرکت")}

    def clean_image(self):
        uploaded_file = self.cleaned_data.get("image")
        return validate_image_upload(uploaded_file) if isinstance(uploaded_file, UploadedFile) else uploaded_file


class CorrectiveExerciseForm(forms.ModelForm):
    class Meta:
        model = CorrectiveExercise
        fields = (
            "name",
            "equipment",
            "abnormality_type",
            "description",
            "media",
            "video_1",
            "video_2",
            "video_3",
        )
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("نام حرکت")}),
            "equipment": forms.Select(attrs={"class": INPUT_CLASS}),
            "abnormality_type": forms.Select(attrs={"class": INPUT_CLASS}),
            "description": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "placeholder": _("توضیحات")}),
            "media": forms.ClearableFileInput(
                attrs={"class": INPUT_CLASS, "accept": "image/*,video/*"}
            ),
            "video_1": forms.ClearableFileInput(
                attrs={"class": INPUT_CLASS, "accept": "video/*"}
            ),
            "video_2": forms.ClearableFileInput(
                attrs={"class": INPUT_CLASS, "accept": "video/*"}
            ),
            "video_3": forms.ClearableFileInput(
                attrs={"class": INPUT_CLASS, "accept": "video/*"}
            ),
        }
        labels = {
            "media": _("تصویر یا ویدیوی قدیمی"),
            "video_1": _("ویدیوی ۱"),
            "video_2": _("ویدیوی ۲"),
            "video_3": _("ویدیوی ۳"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["equipment"].required = False
        self.fields["equipment"].empty_label = _("نامشخص")
        self.fields["abnormality_type"].required = False
        self.fields["abnormality_type"].empty_label = _("نامشخص")

    def clean_media(self):
        uploaded_file = self.cleaned_data.get("media")
        return validate_media_upload(uploaded_file) if isinstance(uploaded_file, UploadedFile) else uploaded_file

    def clean_video_1(self):
        uploaded_file = self.cleaned_data.get("video_1")
        return validate_video_upload(uploaded_file) if isinstance(uploaded_file, UploadedFile) else uploaded_file

    def clean_video_2(self):
        uploaded_file = self.cleaned_data.get("video_2")
        return validate_video_upload(uploaded_file) if isinstance(uploaded_file, UploadedFile) else uploaded_file

    def clean_video_3(self):
        uploaded_file = self.cleaned_data.get("video_3")
        return validate_video_upload(uploaded_file) if isinstance(uploaded_file, UploadedFile) else uploaded_file


class WorkoutProgramForm(forms.ModelForm):
    start_date = JalaliDateField(
        label=_("تاریخ شروع"),
        initial=timezone.localdate,
        help_text=_("تاریخ شمسی را با قالب سال/ماه/روز وارد کنید؛ در پایگاه داده به‌صورت تاریخ استاندارد ذخیره می‌شود."),
        widget=_jalali_date_widget(),
    )
    end_date = JalaliDateField(
        required=False,
        label=_("تاریخ پایان"),
        help_text=_("اختیاری؛ نباید قبل از تاریخ شروع باشد."),
        widget=_jalali_date_widget(),
    )

    class Meta:
        model = WorkoutProgram
        fields = (
            "title",
            "program_type",
            "start_date",
            "end_date",
            "is_published",
            "requires_payment",
            "price",
            "notes",
            "supplements_note",
            "warmup_notes",
            "cooldown_notes",
        )
        widgets = {
            "title": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": _("مثلاً: برنامه حجم ماه اول")}),
            "program_type": forms.Select(attrs={"class": INPUT_CLASS}),
            "is_published": forms.CheckboxInput(attrs={"class": "admin-checkbox"}),
            "requires_payment": forms.CheckboxInput(attrs={"class": "admin-checkbox"}),
            "price": forms.NumberInput(
                attrs={"class": INPUT_CLASS, "min": 0, "step": 1, "inputmode": "numeric", "dir": "ltr"}
            ),
            "notes": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "placeholder": _("توضیحات کلی برنامه")}),
            "supplements_note": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "placeholder": _("مکمل و نکات تغذیه‌ای")}),
            "warmup_notes": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "placeholder": _("توضیحات گرم کردن")}),
            "cooldown_notes": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "placeholder": _("توضیحات سرد کردن")}),
        }

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("program_type"):
            cleaned["program_type"] = WorkoutProgram.ProgramType.NORMAL
        if cleaned.get("requires_payment") and not cleaned.get("price"):
            self.add_error("price", _("برای برنامه پولی مبلغ را وارد کنید."))
        if not cleaned.get("requires_payment"):
            cleaned["price"] = 0
        return cleaned

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["price"].required = False


class JalaliWorkoutProgramForm(WorkoutProgramForm):
    """Use Solar Hijri inputs in the admin auto-programming workflow."""

    start_date = JalaliDateField(
        label=_("تاریخ شروع"),
        initial=timezone.localdate,
        help_text=_("تاریخ شمسی را با قالب سال/ماه/روز وارد کنید؛ در پایگاه داده به‌صورت تاریخ استاندارد ذخیره می‌شود."),
        widget=_jalali_date_widget(),
    )
    end_date = JalaliDateField(
        required=False,
        label=_("تاریخ پایان"),
        help_text=_("اختیاری؛ نباید قبل از تاریخ شروع باشد."),
        widget=_jalali_date_widget(),
    )


class WorkoutProgramPayloadForm(forms.Form):
    days_json = forms.JSONField(
        required=True,
        widget=forms.HiddenInput(),
        label=_("روزهای برنامه"),
    )
    correctives_json = forms.JSONField(
        required=False,
        initial=[],
        widget=forms.HiddenInput(),
        label=_("حرکت‌های اصلاحی"),
    )
    supplements_json = forms.JSONField(
        required=False,
        initial=[],
        widget=forms.HiddenInput(),
        label=_("مکمل‌های برنامه"),
    )
    generation_metadata_json = forms.JSONField(
        required=False,
        initial={},
        widget=forms.HiddenInput(),
        label=_("مبنای تولید برنامه"),
    )

    def clean_days_json(self):
        value = self.cleaned_data["days_json"]
        if not isinstance(value, list):
            raise forms.ValidationError(_("ساختار روزهای برنامه معتبر نیست."))
        return value

    def clean_supplements_json(self):
        value = self.cleaned_data.get("supplements_json") or []
        if not isinstance(value, list):
            raise forms.ValidationError(_("ساختار مکمل‌های برنامه معتبر نیست."))
        return value


def automatic_programming_user_queryset():
    """Return athletes and coach accounts assigned to an administrator."""
    return User.objects.filter(
        Q(is_admin=False, is_coach=False)
        | Q(is_admin=False, is_coach=True, coach__is_admin=True)
    ).order_by("fullname")


class AutomaticProgrammingForm(forms.Form):
    """Inputs used by the automatic workout designer."""

    user = forms.ModelChoiceField(
        queryset=automatic_programming_user_queryset(),
        label=_("ورزشکار"),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )
    equipment_selection = forms.ModelMultipleChoiceField(
        queryset=ExerciseEquipmentType.objects.order_by("name"),
        required=False,
        label=_("تجهیزات در دسترس برای این برنامه"),
        help_text=_("فقط حرکت‌هایی پیشنهاد می‌شوند که تجهیزات موردنیازشان در این فهرست انتخاب شده باشد. برای تمرین بدون وسیله، «وزن بدن» را انتخاب کنید."),
        widget=forms.CheckboxSelectMultiple(attrs={"class": "automatic-equipment-checkbox"}),
    )
    template = forms.ModelChoiceField(
        queryset=ProgramTemplate.objects.none(),
        required=False,
        label=_("قالب شروع برنامه"),
        help_text=_("قالب فقط تقسیم جلسه‌ها، هدف، سطح و چرخه را وارد می‌کند؛ انتخاب نهایی حرکت‌ها با داده‌های همین ورزشکار فیلتر می‌شود."),
        widget=forms.Select(attrs={"class": INPUT_CLASS, "data-program-template": "true"}),
    )
    template_initialized = forms.CharField(required=False, widget=forms.HiddenInput())
    athlete_goal = forms.ChoiceField(
        choices=(),
        required=False,
        label=_("هدف اصلی ورزشکار"),
        help_text=_(
            "هدف قالب شروع در صورت انتخاب، اولویت دارد. در نبود قالبِ دارای هدف، هدف انتخاب‌شده برای ورزشکار و سپس هدف برنامه استفاده می‌شود. "
            "این انتخاب فقط برای همین برنامه است و پروفایل ورزشکار را تغییر نمی‌دهد؛ در حالت انتخاب برنامهٔ هوازی، نوع هوازی حفظ می‌شود."
        ),
        widget=forms.Select(attrs={"class": INPUT_CLASS, "data-athlete-goal": "true"}),
    )
    program_type = forms.ChoiceField(
        choices=WorkoutProgram.ProgramType.choices,
        required=False,
        initial=WorkoutProgram.ProgramType.NORMAL,
        label=_("نوع برنامه"),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )
    difficulty = forms.ModelChoiceField(
        queryset=ExerciseDifficultyLevel.objects.all(),
        label=_("سطح دشواری"),
        help_text=_(
            "این سطح برای انتخاب حرکت‌هاست؛ اگر سابقهٔ ماهانهٔ ورزشکار ثبت شده باشد، حجم هفتگی بر اساس سابقه محاسبه می‌شود."
        ),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )
    seed = forms.CharField(
        required=False,
        max_length=64,
        label=_("بذر بازتولید پیش‌نمایش"),
        help_text=_("برای بازسازی همان انتخاب‌ها، بذر نمایش‌داده‌شده در پیش‌نمایش را وارد کنید."),
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "dir": "ltr", "autocomplete": "off"}),
    )
    priority_enabled = forms.BooleanField(
        required=False,
        label=_("Priority System"),
        widget=forms.CheckboxInput(attrs={"class": "admin-checkbox", "data-priority-toggle": "true"}),
    )
    priority_body_part = forms.ModelChoiceField(
        queryset=ExerciseBodyPart.objects.filter(parent__isnull=True).exclude(name_en="Needs Review").order_by("name"),
        required=False,
        label=_("بخش هدف"),
        widget=forms.Select(attrs={"class": INPUT_CLASS, "data-priority-field": "true"}),
    )
    priority_sessions = forms.IntegerField(
        required=False,
        min_value=1,
        max_value=3,
        label=_("جلسات اولویت‌دار در هفته"),
        widget=forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "max": 3, "dir": "ltr", "data-priority-field": "true"}),
    )
    priority_movements = forms.IntegerField(
        required=False,
        min_value=1,
        max_value=5,
        label=_("تعداد حرکت آغازین در هر جلسه"),
        widget=forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "max": 5, "dir": "ltr", "data-priority-field": "true"}),
    )
    abnormalities = forms.ModelMultipleChoiceField(
        queryset=ExerciseAbnormalityType.objects.all(),
        required=False,
        label=_("ناهنجاری‌های اسکلتی"),
        widget=forms.SelectMultiple(attrs={"class": INPUT_CLASS, "size": 5}),
    )
    sessions_per_week = forms.IntegerField(
        min_value=1, max_value=7, initial=3, label=_("جلسه در هفته"),
        widget=forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "max": 7, "dir": "ltr"}),
    )
    movements_per_session = forms.IntegerField(
        min_value=MIN_MOVEMENTS_PER_SESSION,
        max_value=MAX_MOVEMENTS_PER_SESSION,
        initial=MIN_MOVEMENTS_PER_SESSION,
        label=_("حرکت در هر جلسه (۵ تا ۱۲)"),
        help_text=_(
            "بازهٔ اجرایی هر جلسه ۵ تا ۱۲ حرکت است؛ حرکت‌های سوپرست/تری‌ست هم شمرده می‌شوند. "
            "اگر حجم، زمان یا گزینه‌های واجد شرایط حداقل را تأمین نکند، پیش‌نمایش کمبود را اعلام می‌کند."
        ),
        widget=forms.NumberInput(attrs={
            "class": INPUT_CLASS,
            "min": MIN_MOVEMENTS_PER_SESSION,
            "max": MAX_MOVEMENTS_PER_SESSION,
            "dir": "ltr",
        }),
    )
    goal = forms.ChoiceField(
        choices=(), initial="general", label=_("هدف برنامه"),
        help_text=_(
            "اگر هدف اصلی ورزشکار خالی باشد، هدف برنامه مبنا است. در برنامهٔ هوازی، نوع هوازی انتخاب‌شده ملاک می‌ماند."
        ),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )
    muscle_counts_json = forms.JSONField(
        required=False, initial={}, widget=forms.HiddenInput()
    )
    session_muscle_targets_json = forms.JSONField(
        required=False, initial=[], widget=forms.HiddenInput()
    )
    applied_settings = forms.CharField(required=False, widget=forms.HiddenInput())
    title = forms.CharField(
        max_length=150, initial="",
        label=_("عنوان برنامه"),
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "readonly": "readonly"}),
    )
    is_published = forms.BooleanField(
        required=False, initial=True, label=_("نمایش برای کاربر"),
        widget=forms.CheckboxInput(attrs={"class": "admin-checkbox"}),
    )
    requires_payment = forms.BooleanField(
        required=False,
        label=_("نیازمند پرداخت"),
        widget=forms.CheckboxInput(attrs={"class": "admin-checkbox", "data-payment-toggle": "true"}),
    )
    price = forms.IntegerField(
        required=False,
        min_value=0,
        label=_("هزینه برنامه (تومان)"),
        widget=forms.NumberInput(
            attrs={"class": INPUT_CLASS, "min": 0, "step": 1, "inputmode": "numeric", "dir": "ltr", "data-payment-price": "true"}
        ),
    )

    def clean_muscle_counts_json(self):
        value = self.cleaned_data.get("muscle_counts_json") or {}
        if not isinstance(value, dict):
            raise forms.ValidationError(_("تنظیمات تعداد حرکت بخش‌های انتخاب‌شده معتبر نیست."))
        cleaned = {}
        for muscle_id, count in value.items():
            try:
                muscle_id = str(int(muscle_id))
                count = int(count)
            except (TypeError, ValueError):
                raise forms.ValidationError(_("شناسه یا تعداد حرکت معتبر نیست."))
            if int(muscle_id) <= 0 or count < 0 or count > 20:
                raise forms.ValidationError(_("تعداد حرکت باید بین صفر و بیست باشد."))
            cleaned[muscle_id] = count
        return cleaned

    def clean(self):
        cleaned = super().clean()
        program_type = cleaned.get("program_type")
        sessions = cleaned.get("sessions_per_week")
        invalid_session_message = session_count_error(program_type, sessions)
        if invalid_session_message:
            self.add_error("sessions_per_week", _(invalid_session_message))
        if cleaned.get("priority_enabled"):
            for field_name in ("priority_body_part", "priority_sessions", "priority_movements"):
                if not cleaned.get(field_name):
                    self.add_error(field_name, _("برای فعال‌کردن Priority System این مقدار الزامی است."))
            if sessions and cleaned.get("priority_sessions") and cleaned["priority_sessions"] > sessions:
                self.add_error("priority_sessions", _("تعداد جلسات اولویت‌دار نمی‌تواند از جلسات برنامه بیشتر باشد."))
            if cleaned.get("priority_movements") and cleaned.get("movements_per_session") and cleaned["priority_movements"] > cleaned["movements_per_session"]:
                self.add_error("priority_movements", _("تعداد حرکت‌های اولویت‌دار نمی‌تواند از تعداد حرکت‌های هر جلسه بیشتر باشد."))
        movement_limit = cleaned.get("movements_per_session")
        if movement_limit:
            for session_index, session in enumerate(cleaned.get("session_muscle_targets_json") or []):
                if not isinstance(session, dict):
                    continue
                manual_total = sum(
                    int(entry.get("count", 0) or 0)
                    for entry in session.get("body_parts", [])
                    if isinstance(entry, dict) and entry.get("mode") != "auto"
                )
                manual_total += sum(
                    int(entry.get("count", 0) or 0)
                    for entry in session.get("patterns", [])
                    if isinstance(entry, dict) and entry.get("mode") != "auto"
                )
                if manual_total > movement_limit:
                    self.add_error(
                        "session_muscle_targets_json",
                        _("جلسهٔ %(day)s دارای %(requested)s حرکت دستی است و از سقف %(limit)s حرکت بیشتر می‌شود.")
                        % {"day": session_index + 1, "requested": manual_total, "limit": movement_limit},
                    )
                    break
        if cleaned.get("requires_payment") and not cleaned.get("price"):
            self.add_error("price", _("برای برنامه پولی مبلغ را وارد کنید."))
        if not cleaned.get("requires_payment"):
            cleaned["price"] = 0
        return cleaned

    def clean_session_muscle_targets_json(self):
        value = self.cleaned_data.get("session_muscle_targets_json") or []
        if not isinstance(value, list):
            raise forms.ValidationError(_("تنظیمات عضلات هر جلسه معتبر نیست."))
        sessions = self.cleaned_data.get("sessions_per_week") or 0
        if len(value) > sessions:
            raise forms.ValidationError(_("تعداد تنظیمات جلسه‌ها بیشتر از تعداد جلسه‌های هفته است."))
        body_part_map = {
            item.pk: item
            for item in ExerciseBodyPart.objects.exclude(name_en__in=("Needs Review", "Unclassified"))
            .exclude(parent__name_en="Needs Review")
            .only("pk", "parent_id")
        }
        pattern_ids = {
            str(value)
            for value in ExerciseMovementType.objects.values_list("pk", flat=True)
        }
        cleaned = []
        for session in value:
            if not isinstance(session, dict):
                raise forms.ValidationError(_("ساختار تنظیمات عضلات هر جلسه معتبر نیست."))
            normalized_body_parts = []
            normalized_body_part_counts = {}
            normalized_body_part_modes = {}
            raw_body_parts = session.get("body_parts", [])
            if not isinstance(raw_body_parts, list):
                raise forms.ValidationError(_("ساختار بخش‌های بدن جلسه معتبر نیست."))
            for entry in raw_body_parts:
                if not isinstance(entry, dict):
                    continue
                try:
                    body_part_id = int(entry.get("body_part", entry.get("body_part_id", 0)))
                    count = int(entry.get("count", entry.get("movement_count", 0)))
                except (TypeError, ValueError):
                    raise forms.ValidationError(_("بخش بدن یا تعداد حرکت جلسه معتبر نیست."))
                if body_part_id not in body_part_map:
                    raise forms.ValidationError(_("بخش بدن انتخاب‌شده در کتابخانه معتبر نیست."))
                if count < 0 or count > 20:
                    raise forms.ValidationError(_("تعداد حرکت جلسه باید بین صفر و بیست باشد."))
                mode = str(entry.get("mode") or "manual")
                if mode not in {"auto", "manual"}:
                    raise forms.ValidationError(_("روش تعیین تعداد حرکت معتبر نیست."))
                body_part = body_part_map[body_part_id]
                if any(
                    selected_id == body_part_id
                    or body_part_map[selected_id].parent_id == body_part_id
                    or body_part.parent_id == selected_id
                    for selected_id in normalized_body_parts
                ):
                    raise forms.ValidationError(_("یک دستهٔ اصلی و زیرمجموعهٔ آن را در یک جلسه هم‌زمان انتخاب نکنید."))
                if body_part_id not in normalized_body_parts:
                    normalized_body_parts.append(body_part_id)
                normalized_body_part_counts[body_part_id] = count
                normalized_body_part_modes[body_part_id] = mode

            normalized_muscles = []
            normalized_counts = {}
            if "targets" in session:
                raw_targets = session.get("targets")
                if not isinstance(raw_targets, list):
                    raise forms.ValidationError(_("ساختار هدف‌های جلسه معتبر نیست."))
                for entry in raw_targets:
                    if not isinstance(entry, dict):
                        continue
                    raw_id = entry.get("muscle")
                    try:
                        muscle_id = str(int(raw_id))
                        count = int(entry.get("count", entry.get("movement_count", 0)))
                    except (TypeError, ValueError):
                        raise forms.ValidationError(_("نوع یا تعداد حرکت جلسه معتبر نیست."))
                    if not Muscle.objects.filter(pk=muscle_id).exists():
                        raise forms.ValidationError(_("یکی از عضلات جلسه در فهرست هدف‌ها نیست."))
                    if count < 0 or count > 20:
                        raise forms.ValidationError(_("تعداد حرکت جلسه باید بین صفر و بیست باشد."))
                    if muscle_id not in normalized_muscles:
                        normalized_muscles.append(muscle_id)
                    normalized_counts[muscle_id] = count
            else:
                muscles = session.get("muscles", [])
                counts = session.get("counts", {}) or {}
                if not isinstance(muscles, list) or not isinstance(counts, dict):
                    raise forms.ValidationError(_("ساختار هدف‌های هر جلسه معتبر نیست."))
                for muscle_id in muscles:
                    try:
                        muscle_id = str(int(muscle_id))
                    except (TypeError, ValueError):
                        raise forms.ValidationError(_("عضلهٔ هدف انتخاب‌شده معتبر نیست."))
                    if not Muscle.objects.filter(pk=muscle_id).exists():
                        raise forms.ValidationError(_("یکی از عضلات جلسه در فهرست هدف‌ها نیست."))
                    if muscle_id not in normalized_muscles:
                        normalized_muscles.append(muscle_id)
                    raw_count = counts.get(muscle_id, counts.get(int(muscle_id), 0))
                    try:
                        count = int(raw_count)
                    except (TypeError, ValueError):
                        raise forms.ValidationError(_("تعداد حرکت جلسه معتبر نیست."))
                    if count < 0 or count > 20:
                        raise forms.ValidationError(_("تعداد حرکت جلسه باید بین صفر و بیست باشد."))
                    normalized_counts[muscle_id] = count

            raw_patterns = session.get("patterns", [])
            if not isinstance(raw_patterns, list):
                raise forms.ValidationError(_("ساختار الگوی حرکت جلسه معتبر نیست."))
            normalized_patterns = []
            for entry in raw_patterns:
                if not isinstance(entry, dict):
                    continue
                try:
                    pattern_id = str(int(entry.get("movement_pattern", entry.get("id", 0))))
                    count = int(entry.get("count", 0))
                except (TypeError, ValueError):
                    raise forms.ValidationError(_("الگو یا تعداد حرکت معتبر نیست."))
                if pattern_id not in pattern_ids or count < 0 or count > 20:
                    raise forms.ValidationError(_("الگو یا تعداد حرکت معتبر نیست."))
                mode = str(entry.get("mode") or "manual")
                if mode not in {"auto", "manual"}:
                    raise forms.ValidationError(_("روش تعیین تعداد حرکت معتبر نیست."))
                if count:
                    normalized_patterns.append(
                        {
                            "movement_pattern": pattern_id,
                            "count": count,
                            "mode": mode,
                            "label": str(entry.get("label") or "")[:80],
                        }
                    )
            valid_agonist_pair_ids = {
                f"{first}:{second}" for first, second in AGONIST_ANTAGONIST_PAIRS
            }
            raw_agonist_pairs = session.get("agonist_pairs", [])
            if not isinstance(raw_agonist_pairs, list) or len(raw_agonist_pairs) > len(valid_agonist_pair_ids):
                raise forms.ValidationError(_("ساختار جفت‌های آگونیست/آنتاگونیست معتبر نیست."))
            normalized_agonist_pairs = []
            for pair in raw_agonist_pairs:
                if not isinstance(pair, dict) or str(pair.get("id") or "") not in valid_agonist_pair_ids:
                    raise forms.ValidationError(_("شناسهٔ جفت آگونیست/آنتاگونیست معتبر نیست."))
                pair_data = {"id": str(pair["id"])}
                for input_key, output_key in (
                    ("first_body_parts", "first_body_parts"),
                    ("second_body_parts", "second_body_parts"),
                ):
                    raw_ids = pair.get(input_key, [])
                    if not isinstance(raw_ids, list) or len(raw_ids) > 4:
                        raise forms.ValidationError(_("دسته‌بندی‌های جفت عضلانی معتبر نیستند."))
                    normalized_ids = []
                    for raw_id in raw_ids:
                        try:
                            body_part_id = int(raw_id)
                        except (TypeError, ValueError):
                            raise forms.ValidationError(_("شناسهٔ بخش بدن در جفت عضلانی معتبر نیست."))
                        if body_part_id not in body_part_map:
                            raise forms.ValidationError(_("بخش بدن جفت عضلانی در کتابخانه پیدا نشد."))
                        normalized_ids.append(str(body_part_id))
                    pair_data[output_key] = normalized_ids
                normalized_agonist_pairs.append(pair_data)
            raw_omitted_pairs = session.get("omitted_agonist_pairs", [])
            if not isinstance(raw_omitted_pairs, list):
                raise forms.ValidationError(_("فهرست جفت‌های چرخشی معتبر نیست."))
            normalized_omitted_pairs = [str(pair_id) for pair_id in raw_omitted_pairs]
            if any(pair_id not in valid_agonist_pair_ids for pair_id in normalized_omitted_pairs):
                raise forms.ValidationError(_("یکی از جفت‌های چرخشی معتبر نیست."))
            raw_rotation = session.get("agonist_pair_rotation")
            try:
                normalized_rotation = int(raw_rotation) if raw_rotation is not None else None
            except (TypeError, ValueError):
                raise forms.ValidationError(_("شمارهٔ چرخش جفت‌های تمرینی معتبر نیست."))
            if normalized_rotation is not None and normalized_rotation not in range(4):
                raise forms.ValidationError(_("شمارهٔ چرخش جفت‌های تمرینی معتبر نیست."))
            cleaned.append(
                {
                    "name": str(session.get("name") or "")[:80],
                    "body_parts": [
                        {
                            "body_part": str(body_part_id),
                            "count": normalized_body_part_counts[body_part_id],
                            "mode": normalized_body_part_modes.get(body_part_id, "manual"),
                        }
                        for body_part_id in normalized_body_parts
                    ],
                    "patterns": normalized_patterns,
                    "agonist_pairs": normalized_agonist_pairs,
                    "omitted_agonist_pairs": normalized_omitted_pairs,
                    "agonist_pair_rotation": normalized_rotation,
                    "agonist_catalog_shortages": [],
                    "targets": [
                        {
                            "muscle": muscle_id,
                            "count": normalized_counts[muscle_id],
                        }
                        for muscle_id in normalized_muscles
                    ],
                    "muscles": normalized_muscles,
                    "counts": normalized_counts,
                }
            )
        return cleaned

    def __init__(self, *args, **kwargs):
        actor = kwargs.pop("actor", None)
        coach_mode = kwargs.pop("coach_mode", False)
        super().__init__(*args, **kwargs)
        self.fields["user"].label_from_instance = self._user_label
        if actor is not None:
            from account.services.program_template_service import ProgramTemplateService

            self.fields["template"].queryset = ProgramTemplateService.accessible_to(actor)
        choices = self._database_goal_choices()
        self.fields["athlete_goal"].choices = (
            (("", _("استفاده از هدف پروفایل یا هدف برنامه")),)
            + choices
        )
        self.fields["goal"].choices = choices
        if self.fields["goal"].initial not in {value for value, _ in choices}:
            self.fields["goal"].initial = choices[0][0] if choices else None

    @classmethod
    def _database_goal_choices(cls):
        """Build the automatic-program goals from the managed goal catalog."""
        return ExerciseGoalService.choices()

    @staticmethod
    def _user_label(user):
        name_parts = " ".join(
            value.strip()
            for value in (user.first_name or "", user.last_name or "")
            if value and value.strip()
        )
        name = name_parts or user.fullname or _("بدون نام")
        if name_parts and user.fullname and user.fullname != name_parts:
            name = f"{name} ({user.fullname})"
        role_label = f" · {_('مربی')}" if user.is_coach else ""
        return f"{name} — {user.phone}{role_label}"

    def clean_correctives_json(self):
        value = self.cleaned_data.get("correctives_json") or []
        if not isinstance(value, list):
            raise forms.ValidationError(_("ساختار حرکت‌های اصلاحی معتبر نیست."))
        return value


class MuscleVolumeLandmarkForm(forms.ModelForm):
    class Meta:
        model = MuscleVolumeLandmark
        fields = ("body_part", "training_goal", "experience_band", "mev", "mav", "mrv")
        widgets = {
            "body_part": forms.Select(attrs={"class": INPUT_CLASS}),
            "training_goal": forms.Select(attrs={"class": INPUT_CLASS}),
            "experience_band": forms.Select(attrs={"class": INPUT_CLASS}),
            "mev": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 40, "dir": "ltr"}),
            "mav": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 40, "dir": "ltr"}),
            "mrv": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 40, "dir": "ltr"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["body_part"].queryset = ExerciseBodyPart.objects.filter(
            parent__isnull=True
        ).exclude(name_en="Needs Review").order_by("name")

    def clean(self):
        cleaned = super().clean()
        body_part = cleaned.get("body_part")
        training_goal = cleaned.get("training_goal")
        experience_band = cleaned.get("experience_band")
        if body_part and body_part.parent_id:
            self.add_error("body_part", _("حجم هفتگی فقط برای دستهٔ اصلی بدن ثبت می‌شود."))
        if body_part and training_goal and experience_band:
            duplicate = MuscleVolumeLandmark.objects.filter(
                body_part=body_part,
                training_goal=training_goal,
                experience_band=experience_band,
            )
            if self.instance.pk:
                duplicate = duplicate.exclude(pk=self.instance.pk)
            if duplicate.exists():
                raise forms.ValidationError(
                    _("برای همین دستهٔ بدن، هدف و سطح تجربه قبلاً مقدار ثبت شده است؛ مورد موجود را ویرایش کنید.")
                )
        mev, mav, mrv = cleaned.get("mev"), cleaned.get("mav"), cleaned.get("mrv")
        if None not in (mev, mav, mrv) and not mev <= mav <= mrv:
            raise forms.ValidationError(_("مقادیر باید به ترتیب MEV ≤ MAV ≤ MRV باشند."))
        return cleaned


class ProgramTemplateForm(forms.ModelForm):
    class Meta:
        model = ProgramTemplate
        fields = (
            "title", "training_goal", "difficulty", "days_per_week", "weeks",
            "payload", "is_shared_with_enabled_coaches", "shared_with",
        )
        widgets = {
            "title": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "training_goal": forms.Select(attrs={"class": INPUT_CLASS}),
            "difficulty": forms.Select(attrs={"class": INPUT_CLASS}),
            "days_per_week": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "max": 7, "dir": "ltr"}),
            "weeks": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "max": 18, "dir": "ltr"}),
            "payload": forms.HiddenInput(),
            "is_shared_with_enabled_coaches": forms.CheckboxInput(attrs={"class": "admin-checkbox"}),
            "shared_with": forms.SelectMultiple(attrs={"class": INPUT_CLASS, "size": 6}),
        }

    def __init__(self, *args, **kwargs):
        actor = kwargs.pop("actor", None)
        coach_mode = kwargs.pop("coach_mode", False)
        super().__init__(*args, **kwargs)
        self.fields["shared_with"].queryset = User.objects.filter(
            is_coach=True,
            is_active=True,
        ).filter(
            Q(is_superuser=True)
            | Q(can_use_automatic_programming=True)
            | Q(
                groups__permissions__content_type__app_label="account",
                groups__permissions__codename="coach_use_automatic_programming",
            )
            | Q(
                user_permissions__content_type__app_label="account",
                user_permissions__codename="coach_use_automatic_programming",
            )
        ).distinct().order_by("fullname")
        self.fields["days_per_week"].initial = self.fields["days_per_week"].initial or 3
        self.fields["payload"].required = False
        self.fields["payload"].help_text = _(
            "برای هر جلسه بخش‌های هدف و تعداد حرکت را انتخاب کنید؛ قالب فقط ساختار جلسه‌ها را مشخص می‌کند و حرکت نهایی با توجه به تجهیزات و محدودیت ورزشکار انتخاب می‌شود."
        )
        if actor is not None and (coach_mode or not getattr(actor, "is_admin", False)):
            self.fields["shared_with"].disabled = True
            self.fields["is_shared_with_enabled_coaches"].disabled = True

    def clean_payload(self):
        payload = self.cleaned_data.get("payload") or {}
        if not isinstance(payload, dict):
            raise forms.ValidationError(_("محتوای قالب باید یک شیء JSON باشد."))
        targets = payload.get("session_muscle_targets")
        if targets is not None and (not isinstance(targets, list) or len(targets) > 7):
            raise forms.ValidationError(_("تقسیم جلسه‌های قالب باید یک فهرست حداکثر هفت‌تایی باشد."))
        return payload
