import re

from django import forms
from django.contrib.auth.forms import PasswordChangeForm
from django.core.exceptions import ValidationError
from django.core.validators import MinLengthValidator, RegexValidator
from django.utils.translation import gettext_lazy as _

from account.models import (
    AthleteTrainingProfile,
    CoachApplication,
    CoachResumeEntry,
    CoachResumeProfile,
    ExerciseEquipmentType,
    ExerciseSuggestion,
    MeasurementMethod,
    User,
)
from account.services.exercise_goal_service import ExerciseGoalService
from account.utils import normalize_digits, normalize_phone_number
from account.validators import (
    AUDIO_UPLOAD_TYPES,
    IMAGE_UPLOAD_TYPES,
    VIDEO_UPLOAD_TYPES,
    validate_image_upload,
    validate_media_upload,
    validate_pdf_upload,
    validate_phone_number,
    validate_upload,
)
INPUT_CLASS = (
    "form-input enterprise-input w-full h-11 !ring-0 !ring-offset-0 bg-secondary "
    "border-border focus:border-border rounded-xl text-sm text-foreground px-5"
)


class OtpForm(forms.Form):
    phone = forms.CharField(
        widget=forms.TextInput(
            attrs={
                "class": INPUT_CLASS,
                "placeholder": _("شماره تلفن خود را وارد کنید"),
                "inputmode": "tel",
                "autocomplete": "tel",
                "dir": "ltr",
            }
        ),
    )

    def clean_phone(self):
        return validate_phone_number(self.cleaned_data.get("phone"))


class CheckOtp(forms.Form):
    code = forms.CharField(
        widget=forms.TextInput(
            attrs={
                "class": INPUT_CLASS,
                "placeholder": _("کد را وارد کنید"),
                "inputmode": "numeric",
                "autocomplete": "one-time-code",
                "dir": "ltr",
            }
        ),
    )

    def clean_code(self):
        code = normalize_digits(self.cleaned_data.get("code"))
        if not re.match(r"^\d{5}$", code or ""):
            raise ValidationError(_("لطفا کد 5 رقمی وارد کنید"))
        return code


class UserEditForm(forms.ModelForm):
    class Meta:
        model = User
        fields = (
            "first_name",
            "last_name",
            "fullname",
            "email",
            "biography",
            "web_site",
            "github",
            "linkdin",
            "telegram",
            "profile_picture",
        )
        labels = {
            "first_name": _("نام"),
            "last_name": _("نام خانوادگی"),
            "fullname": _("نام کاربری"),
        }
        widgets = {
            "first_name": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "last_name": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "email": forms.EmailInput(attrs={"class": INPUT_CLASS}),
            "fullname": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "biography": forms.Textarea(
                attrs={
                    "class": (
                        "form-textarea w-full min-h-[132px] !ring-0 !ring-offset-0 bg-secondary "
                        "border-border focus:border-border rounded-2xl text-sm text-foreground px-5 py-4"
                    )
                }
            ),
            "web_site": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "github": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "linkdin": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "telegram": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "profile_picture": forms.FileInput(
                attrs={
                    "class": INPUT_CLASS + " profile-avatar-field__input",
                    "accept": "image/jpeg,image/png,image/webp,image/gif",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
        self.fields["last_name"].required = True

    def clean_email(self):
        email = self.cleaned_data.get("email")
        if not email:
            raise ValidationError(_("لطفا ایمیل خود را وارد کنید."))
        if User.objects.filter(email=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_("این ایمیل قبلا توسط کاربر دیگری ثبت شده است."))
        return email

    def clean_fullname(self):
        fullname = (self.cleaned_data.get("fullname") or "").strip()
        if not fullname:
            raise ValidationError(_("لطفا نام کاربری را وارد کنید."))
        if User.objects.filter(fullname=fullname).exclude(pk=self.instance.pk).exists():
            raise ValidationError(_("این نام کاربری قبلا توسط کاربر دیگری انتخاب شده است."))
        return fullname

    def clean_profile_picture(self):
        uploaded_file = self.cleaned_data.get("profile_picture")
        # When no new file is chosen the ModelForm puts the existing FieldFile
        # back into cleaned_data. It has no content_type and must not be run
        # through the upload validator, otherwise editing any other field fails
        # for users who already have an avatar.
        if not uploaded_file or not hasattr(uploaded_file, "content_type"):
            return uploaded_file
        return validate_image_upload(uploaded_file)

    def save(self, commit=True):
        old_picture = None
        if "profile_picture" in self.changed_data and self.instance.pk:
            old_picture = (
                User.objects.filter(pk=self.instance.pk)
                .values_list("profile_picture", flat=True)
                .first()
            )

        instance = super().save(commit=commit)

        # Delete the previous avatar only after the new one is safely stored.
        if commit and old_picture:
            try:
                instance.profile_picture.storage.delete(old_picture)
            except Exception:
                pass
        return instance


class NumberEditForm(forms.Form):
    phone_number_new = forms.CharField(
        required=True,
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "inputmode": "tel", "autocomplete": "tel", "dir": "ltr"}),
        error_messages={
            "required": _("لطفا شماره تماس جدید را وارد کنید."),
            "invalid": _("فرمت شماره تماس نامعتبر است."),
        },
    )

    def clean_phone_number_new(self):
        phone_number = normalize_phone_number(self.cleaned_data.get("phone_number_new"))
        if not re.match(r"^\d{11}$", phone_number or ""):
            raise ValidationError(_("لطفا یک شماره تماس 11 رقمی وارد کنید."))
        if User.objects.filter(phone=phone_number).exists():
            raise ValidationError(_("این شماره تماس قبلا ثبت شده است."))
        return phone_number


class WeightForm(forms.Form):
    weight = forms.DecimalField(
        label=_("وزن"),
        min_value=20,
        max_value=400,
        decimal_places=1,
        widget=forms.NumberInput(
            attrs={
                "class": INPUT_CLASS,
                "placeholder": _("وزن خود را وارد کنید"),
                "inputmode": "decimal",
                "step": "0.1",
                "dir": "ltr",
                "data-select-all-on-focus": "true",
            }
        ),
    )
    measured_at = forms.DateField(
        required=False,
        label=_("تاریخ اندازه‌گیری"),
        widget=forms.DateInput(attrs={"class": INPUT_CLASS, "type": "date", "dir": "ltr"}),
    )
    measurement_method = forms.ChoiceField(
        required=False,
        label=_("روش اندازه‌گیری"),
        choices=MeasurementMethod.choices,
        initial=MeasurementMethod.SELF_REPORTED,
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )
    protocol_version = forms.CharField(
        required=False,
        max_length=40,
        label=_("روش‌کار یا نسخه پروتکل (اختیاری)"),
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "maxlength": 40}),
    )


class HeightForm(forms.Form):
    height = forms.DecimalField(
        label=_("قد"),
        min_value=50,
        max_value=260,
        decimal_places=1,
        widget=forms.NumberInput(
            attrs={
                "class": INPUT_CLASS,
                "placeholder": _("قد خود را وارد کنید"),
                "inputmode": "decimal",
                "step": "0.1",
                "dir": "ltr",
                "data-select-all-on-focus": "true",
            }
        ),
    )
    measured_at = forms.DateField(
        required=False,
        label=_("تاریخ اندازه‌گیری"),
        widget=forms.DateInput(attrs={"class": INPUT_CLASS, "type": "date", "dir": "ltr"}),
    )
    measurement_method = forms.ChoiceField(
        required=False,
        label=_("روش اندازه‌گیری"),
        choices=MeasurementMethod.choices,
        initial=MeasurementMethod.SELF_REPORTED,
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )
    protocol_version = forms.CharField(
        required=False,
        max_length=40,
        label=_("روش‌کار یا نسخه پروتکل (اختیاری)"),
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "maxlength": 40}),
    )


class BirthDateForm(forms.Form):
    birth_date = forms.CharField(
        label=_("تاریخ تولد"),
        max_length=10,
        widget=forms.TextInput(
            attrs={
                "class": INPUT_CLASS,
                "placeholder": "1368/05/23",
                "inputmode": "numeric",
                "dir": "ltr",
            }
        ),
    )

    def clean_birth_date(self):
        value = (self.cleaned_data.get("birth_date") or "").strip()
        if not re.match(r"^\d{4}/\d{2}/\d{2}$", value):
            raise ValidationError(_("لطفا تاریخ را با فرمت 1368/05/23 وارد کنید."))
        return value


class BloodGroupForm(forms.Form):
    blood_group = forms.ChoiceField(
        label=_("گروه خونی"),
        choices=User.BloodGroupChoices.choices,
        widget=forms.RadioSelect(
            attrs={
                "class": "blood-group-options",
            }
        ),
    )


COACH_REQUEST_MAX_BYTES = 15 * 1024 * 1024
COACH_REQUEST_ALLOWED_EXTENSIONS = {"pdf", "jpg", "jpeg", "png", "webp", "gif", "mp4", "webm", "mov", "m4v", "ogv", "mp3", "wav", "ogg", "m4a", "aac"}
COACH_REQUEST_ALLOWED_MIME_TYPES = {
    "application/pdf",
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/gif",
    "video/mp4",
    "video/webm",
    "video/quicktime",
    "video/x-m4v",
    "video/ogg",
    "audio/mpeg",
    "audio/mp3",
    "audio/wav",
    "audio/x-wav",
    "audio/ogg",
    "audio/mp4",
    "audio/x-m4a",
    "audio/aac",
}
COACH_REQUEST_EXTENSION_MIME_TYPES = {
    "pdf": {"application/pdf"},
    **{extension: {mime} for extension, mime in IMAGE_UPLOAD_TYPES.items()},
    **VIDEO_UPLOAD_TYPES,
    **AUDIO_UPLOAD_TYPES,
}


def validate_coach_request_file(uploaded_file):
    return validate_upload(
        uploaded_file,
        allowed_extensions=COACH_REQUEST_ALLOWED_EXTENSIONS,
        allowed_content_types=COACH_REQUEST_ALLOWED_MIME_TYPES,
        extension_content_types=COACH_REQUEST_EXTENSION_MIME_TYPES,
        max_bytes=COACH_REQUEST_MAX_BYTES,
        message=_("فقط فایل‌های تصویر، ویدیو، صدا یا PDF مجاز هستند."),
    )


class CoachRequestForm(forms.ModelForm):
    WORKOUT_TYPE_CHOICES = (
        (_("فضای تمرین"), (
            ("gym_weights", _("تمرین با وزنه در باشگاه")),
            ("home", _("تمرین در خانه")),
        )),
        (_("تمرین‌های هوازی خارج از باشگاه"), (
            ("outdoor_running", _("دویدن")),
            ("outdoor_swimming", _("شنا")),
            ("outdoor_hiking", _("کوهنوردی")),
            ("outdoor_cycling", _("دوچرخه‌سواری")),
        )),
    )

    workout_types = forms.MultipleChoiceField(
        label=_("انواع برنامه تمرینی"),
        required=False,
        choices=WORKOUT_TYPE_CHOICES,
        widget=forms.CheckboxSelectMultiple(attrs={
            "class": "coach-workout-types",
            "aria-describedby": "coach-workout-types-help",
            "aria-labelledby": "coach-workout-types-label",
        }),
    )
    available_equipment = forms.ModelMultipleChoiceField(
        queryset=ExerciseEquipmentType.objects.order_by("name"),
        required=False,
        label=_("تجهیزات در دسترس"),
        widget=forms.CheckboxSelectMultiple(attrs={"class": "coach-equipment-checkboxes"}),
    )

    class Meta:
        from account.models import CoachRequest

        model = CoachRequest
        fields = (
            "sessions_per_week",
            "wants_diet",
            "wants_workout",
            "save_only",
            "workout_types",
            "available_equipment",
            "training_experience_years",
            "training_sports",
            "height_cm",
            "weight_kg",
            "wrist_cm",
            "wrist_left_cm",
            "forearm_cm",
            "forearm_left_cm",
            "arm_rest_cm",
            "arm_rest_left_cm",
            "arm_flexed_cm",
            "arm_flexed_left_cm",
            "chest_cm",
            "shoulders_cm",
            "waist_cm",
            "abdomen_cm",
            "hips_cm",
            "sit_height_cm",
            "shoulder_width_cm",
            "hip_width_cm",
            "elbow_width_cm",
            "knee_width_cm",
            "thigh_cm",
            "calf_cm",
            "thigh_left_cm",
            "calf_left_cm",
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
            "pain_notes",
            "illness_notes",
            "diet_restrictions",
        )
        widgets = {
            "sessions_per_week": forms.Select(attrs={"class": INPUT_CLASS}),
            "wants_diet": forms.CheckboxInput(attrs={"class": "coach-request-checkbox"}),
            "wants_workout": forms.CheckboxInput(attrs={"class": "coach-request-checkbox"}),
            "save_only": forms.CheckboxInput(attrs={"class": "coach-request-checkbox"}),
            "training_sports": forms.Textarea(
                attrs={
                    "class": INPUT_CLASS,
                    "rows": 3,
                    "placeholder": _("مثلاً بدنسازی، شنا و دویدن"),
                }
            ),
            "pain_notes": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "placeholder": _("در صورت وجود درد یا آسیب، توضیح دهید")}),
            "illness_notes": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "placeholder": _("بیماری زمینه‌ای (اختیاری)")}),
            "diet_restrictions": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3, "placeholder": _("محدودیت‌های غذایی (اختیاری)")}),
        }

    # Fields the form makes mandatory (DB columns stay nullable so legacy rows are valid).
    REQUIRED_BODY_FIELDS = ("height_cm", "weight_kg", "wrist_cm", "waist_cm", "abdomen_cm", "hips_cm")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        measure_fields = (
            "wrist_cm", "wrist_left_cm", "forearm_cm", "forearm_left_cm",
            "arm_rest_cm", "arm_rest_left_cm", "arm_flexed_cm", "arm_flexed_left_cm", "chest_cm",
            "shoulders_cm", "waist_cm", "abdomen_cm", "hips_cm", "thigh_cm", "calf_cm",
            "thigh_left_cm", "calf_left_cm", "sit_height_cm", "shoulder_width_cm", "hip_width_cm",
            "elbow_width_cm", "knee_width_cm",
        )
        for name in measure_fields:
            self.fields[name].widget = forms.NumberInput(
                attrs={
                    "class": INPUT_CLASS,
                    "inputmode": "decimal",
                    "dir": "ltr",
                    "step": "0.1",
                    "min": "0",
                    "data-select-all-on-focus": "true",
                }
            )
        measurement_help = {
            "wrist_cm": _("متر را دور باریک‌ترین بخش مچ بگذارید؛ به پوست فشار ندهید."),
            "wrist_left_cm": _("متر را دور باریک‌ترین بخش مچ چپ بگذارید؛ به پوست فشار ندهید."),
            "forearm_cm": _("ساعد را آزاد نگه دارید و دور پهن‌ترین بخش آن را اندازه بگیرید."),
            "forearm_left_cm": _("ساعد چپ را آزاد نگه دارید و دور پهن‌ترین بخش آن را اندازه بگیرید."),
            "arm_rest_cm": _("بازو کنار بدن و رها باشد؛ متر را دور میانهٔ بازو بگذارید."),
            "arm_rest_left_cm": _("بازوی چپ کنار بدن و رها باشد؛ متر را دور میانهٔ بازو بگذارید."),
            "arm_flexed_cm": _("شانه را ۹۰ درجه بالا و آرنج را ۴۵ درجه خم کنید؛ دست را مشت و بازو را منقبض کنید."),
            "arm_flexed_left_cm": _("شانه را ۹۰ درجه بالا و آرنج را ۴۵ درجه خم کنید؛ دست را مشت و بازوی چپ را منقبض کنید."),
            "chest_cm": _("متر را افقی دور قفسهٔ سینه بگیرید؛ تنفس طبیعی باشد و متر بدن را نفشارد."),
            "shoulders_cm": _("متر را افقی دور برجسته‌ترین بخش شانه‌ها و سینه بگذرانید."),
            "waist_cm": _("در حالت ایستاده متر را بصورت افقی دور باریک ترین بخش کمر بگیرید."),
            "abdomen_cm": _("متر را هم‌سطح ناف و افقی بگیرید؛ شکم را رها کنید و متر را نکشید."),
            "hips_cm": _("متر را افقی دور برجسته‌ترین بخش باسن بگیرید، بدون فشردن پوست."),
            "thigh_cm": _("متر را دور پهن‌ترین بخش ران بگیرید؛ وزن را روی هر دو پا پخش کنید."),
            "calf_cm": _("متر را دور پهن‌ترین بخش ساق بگیرید و پا را رها نگه دارید."),
            "thigh_left_cm": _("متر را دور پهن‌ترین بخش ران چپ بگیرید؛ وزن را روی هر دو پا پخش کنید."),
            "calf_left_cm": _("متر را دور پهن‌ترین بخش ساق چپ بگیرید و پا را رها نگه دارید."),
            "sit_height_cm": _("روی سطح ثابت صاف بنشینید و سر را رو به جلو نگه دارید؛ از سطح نشیمن تا فرق سر بسنجید."),
            "shoulder_width_cm": _("فاصلهٔ استخوانی بین دو سر شانه (آکرومیون) را با ابزار پهناسنج بگیرید."),
            "hip_width_cm": _("فاصلهٔ بین دو برجستگی استخوانی بالای لگن را با پهناسنج اندازه بگیرید."),
            "elbow_width_cm": _("شانه و آرنج را ۹۰ درجه خم کنید؛ فاصلهٔ اپی‌کندیل داخلی و خارجی بازو را با کولیس پهنا بسنجید."),
            "knee_width_cm": _("نشسته و با زانوی ۹۰ درجه، فاصلهٔ کندیل داخلی و خارجی ران را با کولیس پهنا بسنجید."),
        }
        for name, help_text in measurement_help.items():
            self.fields[name].help_text = help_text
        for name in ("height_cm", "weight_kg"):
            self.fields[name].widget = forms.NumberInput(
                attrs={
                    "class": INPUT_CLASS,
                    "inputmode": "decimal",
                    "dir": "ltr",
                    "step": "0.1",
                    "min": "0",
                    "data-select-all-on-focus": "true",
                }
            )
        self.fields["training_experience_years"].widget = forms.NumberInput(
            attrs={
                "class": INPUT_CLASS,
                "inputmode": "numeric",
                "dir": "ltr",
                "step": "1",
                "min": "0",
                "max": "100",
                "data-select-all-on-focus": "true",
            }
        )
        for name in (
            "chest_armpit_men_mm", "axilla_mm", "subscapular_mm", "abdominal_mm", "suprailiac_mm",
            "chest_mm", "biceps_mm", "triceps_mm", "thigh_mm", "calf_mm",
        ):
            self.fields[name].widget = forms.NumberInput(
                attrs={
                    "class": INPUT_CLASS,
                    "inputmode": "decimal",
                    "dir": "ltr",
                    "step": "0.1",
                    "min": "0",
                    "data-select-all-on-focus": "true",
                }
            )
        for name in self.REQUIRED_BODY_FIELDS:
            self.fields[name].required = True

    def clean(self):
        cleaned_data = super().clean()
        if not any(cleaned_data.get(name) for name in ("wants_diet", "wants_workout", "save_only")):
            raise ValidationError(_("حداقل یکی از نوع درخواست‌ها را انتخاب کنید."))
        return cleaned_data


class ProfileCoachSelectionForm(forms.Form):
    coach = forms.ModelChoiceField(
        queryset=User.objects.filter(is_coach=True, is_active=True).order_by("fullname"),
        label=_("مربی موردنظر"),
        empty_label=_("انتخاب مربی"),
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )


class AthleteTrainingProfileForm(forms.ModelForm):
    WEEKDAY_CHOICES = (
        ("sat", _("شنبه")),
        ("sun", _("یکشنبه")),
        ("mon", _("دوشنبه")),
        ("tue", _("سه‌شنبه")),
        ("wed", _("چهارشنبه")),
        ("thu", _("پنجشنبه")),
        ("fri", _("جمعه")),
    )

    preferred_days = forms.MultipleChoiceField(
        choices=WEEKDAY_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label=_("روزهای ترجیحی تمرین"),
    )
    available_equipment = forms.ModelMultipleChoiceField(
        queryset=ExerciseEquipmentType.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label=_("تجهیزات در دسترس"),
    )

    class Meta:
        model = AthleteTrainingProfile
        fields = (
            "primary_goal",
            "target_date",
            "sessions_per_week",
            "experience_months",
            "session_duration_minutes",
            "preferred_days",
            "available_equipment",
        )
        widgets = {
            "primary_goal": forms.Select(attrs={"class": INPUT_CLASS}),
            "target_date": forms.DateInput(attrs={"class": INPUT_CLASS, "type": "date", "dir": "ltr"}),
            "sessions_per_week": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "max": 7, "step": 1}),
            "experience_months": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "max": 1200, "step": 1}),
            "session_duration_minutes": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 15, "max": 180, "step": 5, "inputmode": "numeric", "dir": "ltr"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["primary_goal"] = forms.ChoiceField(
            choices=ExerciseGoalService.choices(),
            required=True,
            initial=self.instance.primary_goal or "general",
            label=_("هدف اصلی تمرین"),
            widget=forms.Select(attrs={"class": INPUT_CLASS}),
        )
        self.fields["available_equipment"].queryset = ExerciseEquipmentType.objects.order_by("name")
        self.fields["preferred_days"].initial = self.instance.preferred_days or []
        self.fields["experience_months"].label = _("سابقه تمرین، ماه")

    def save(self, commit=True):
        profile = super().save(commit=False)
        months = self.cleaned_data.get("experience_months")
        profile.experience_years = months // 12 if months is not None else None
        if commit:
            profile.save()
            self.save_m2m()
        return profile

    def clean_primary_goal(self):
        return ExerciseGoalService.canonical_key(self.cleaned_data["primary_goal"])


class PasswordResetRequestForm(forms.Form):
    phone = forms.CharField(
        label=_("شماره تماس"),
        max_length=11,
        widget=forms.TextInput(
            attrs={
                "class": INPUT_CLASS,
                "placeholder": _("شماره تماس ثبت‌شده در حساب"),
                "inputmode": "tel",
                "autocomplete": "tel",
                "dir": "ltr",
            }
        ),
    )

    def clean_phone(self):
        phone = normalize_phone_number(self.cleaned_data.get("phone"))
        if not re.match(r"^\d{11}$", phone):
            raise ValidationError(_("لطفا یک شماره تماس ۱۱ رقمی وارد کنید."))
        if not User.objects.filter(phone=phone).exists():
            raise ValidationError(_("حسابی با این شماره تماس پیدا نشد."))
        return phone


class PasswordResetConfirmForm(forms.Form):
    code = forms.CharField(
        label=_("کد تایید"),
        max_length=5,
        widget=forms.TextInput(
            attrs={
                "class": INPUT_CLASS,
                "placeholder": _("کد پنج رقمی"),
                "inputmode": "numeric",
                "autocomplete": "one-time-code",
                "dir": "ltr",
            }
        ),
        validators=[RegexValidator(regex=r"^\d{5}$", message=_("لطفا کد ۵ رقمی وارد کنید."))],
    )
    new_password1 = forms.CharField(
        label=_("رمز عبور جدید"),
        widget=forms.PasswordInput(attrs={"class": INPUT_CLASS, "placeholder": _("رمز عبور جدید")}),
        validators=[
            MinLengthValidator(8, message=_("رمز عبور باید حداقل ۸ کاراکتر باشد.")),
            RegexValidator(
                r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d).+$",
                message=_("رمز عبور باید شامل حرف کوچک، حرف بزرگ و عدد باشد."),
            ),
        ],
    )
    new_password2 = forms.CharField(
        label=_("تکرار رمز عبور جدید"),
        widget=forms.PasswordInput(attrs={"class": INPUT_CLASS, "placeholder": _("تکرار رمز عبور جدید")}),
    )

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("new_password1")
        password_confirm = cleaned_data.get("new_password2")
        if password and password_confirm and password != password_confirm:
            self.add_error("new_password2", _("رمز عبور جدید و تکرار آن یکسان نیستند."))
        return cleaned_data


class FormRegister(forms.Form):
    fullname = forms.CharField(
        label=_("نام و نام خانوادگی"),
        max_length=150,
        widget=forms.TextInput(attrs={"placeholder": _("نام و نام خانوادگی"), "autocomplete": "name"}),
    )
    password = forms.CharField(
        label=_("رمز عبور"),
        widget=forms.PasswordInput(attrs={"placeholder": _("رمز عبور"), "autocomplete": "new-password"}),
    )
    password_confirm = forms.CharField(
        label=_("تایید رمز عبور"),
        widget=forms.PasswordInput(attrs={"placeholder": _("تکرار رمز عبور"), "autocomplete": "new-password"}),
    )
    phone = forms.CharField(
        label=_("شماره تلفن"),
        max_length=11,
        widget=forms.TextInput(attrs={"placeholder": _("شماره تماس"), "inputmode": "tel", "autocomplete": "tel", "dir": "ltr"}),
    )

    def clean_fullname(self):
        fullname = (self.cleaned_data.get("fullname") or "").strip()
        if not fullname:
            raise ValidationError(_("نام کاربری نمی‌تواند خالی باشد."))
        if not re.match(r"^[\w\s\u0600-\u06FF.\-]+$", fullname, flags=re.UNICODE):
            raise ValidationError(_("نام و نام خانوادگی باید فقط شامل حروف، اعداد و فاصله باشد."))
        if User.objects.filter(fullname=fullname).exists():
            raise ValidationError(_("این نام و نام خانوادگی قبلا ثبت شده است."))
        return fullname

    def clean_phone(self):
        phone = normalize_phone_number(self.cleaned_data.get("phone"))
        if len(phone) != 11 or not phone.isdigit():
            raise ValidationError(_("لطفا شماره تماس معتبر وارد کنید."))
        if User.objects.filter(phone=phone).exists():
            raise ValidationError(_("این شماره تماس قبلا ثبت شده است."))
        return phone

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        password_confirm = cleaned_data.get("password_confirm")
        if password and password_confirm and password != password_confirm:
            self.add_error("password_confirm", _("رمز عبور با تایید رمز عبور مطابقت ندارد."))
        return cleaned_data

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.update({"class": INPUT_CLASS})


class PasswordChanged(PasswordChangeForm):
    old_password = forms.CharField(
        max_length=128,
        widget=forms.PasswordInput(attrs={"class": INPUT_CLASS, "placeholder": _("کلمه عبور فعلی"), "autocomplete": "current-password"}),
        error_messages={"required": _("لطفا کلمه عبور فعلی خود را وارد کنید")},
    )
    new_password1 = forms.CharField(
        max_length=128,
        widget=forms.PasswordInput(attrs={"class": INPUT_CLASS, "placeholder": _("کلمه عبور جدید"), "autocomplete": "new-password"}),
        error_messages={"required": _("لطفا کلمه عبور جدید خود را وارد کنید")},
        validators=[
            MinLengthValidator(8, message=_("کلمه عبور باید حداقل 8 کاراکتر داشته باشد")),
            RegexValidator(
                r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d).+$",
                message=_("کلمه عبور باید حداقل یک حرف کوچک، یک حرف بزرگ و یک عدد داشته باشد"),
            ),
        ],
    )
    new_password2 = forms.CharField(
        max_length=128,
        widget=forms.PasswordInput(attrs={"class": INPUT_CLASS, "placeholder": _("تکرار کلمه عبور جدید"), "autocomplete": "new-password"}),
        error_messages={"required": _("لطفا تکرار کلمه عبور جدید خود را وارد کنید")},
        validators=[
            MinLengthValidator(8, message=_("تکرار کلمه عبور باید حداقل 8 کاراکتر داشته باشد")),
            RegexValidator(
                r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d).+$",
                message=_("تکرار کلمه عبور باید حداقل یک حرف کوچک، یک حرف بزرگ و یک عدد داشته باشد"),
            ),
        ],
    )

    def clean(self):
        cleaned_data = super().clean()
        new_password1 = cleaned_data.get("new_password1")
        new_password2 = cleaned_data.get("new_password2")
        if new_password1 and new_password2 and new_password1 != new_password2:
            self.add_error("new_password2", _("کلمه عبور جدید و تکرار آن یکسان نیستند"))
        return cleaned_data


class FormLogin(forms.Form):
    fullname = forms.CharField(
        label=_("نام کاربری"),
        max_length=150,
        widget=forms.TextInput(attrs={"placeholder": _("نام کاربری"), "autocomplete": "username"}),
    )
    password = forms.CharField(
        label=_("رمز عبور"),
        widget=forms.PasswordInput(attrs={"placeholder": _("رمز عبور"), "autocomplete": "current-password"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.update({"class": INPUT_CLASS})


class CoachApplicationForm(forms.ModelForm):
    """Athlete request to be promoted to a coach account."""

    class Meta:
        model = CoachApplication
        fields = ("full_name", "phone", "biography", "resume", "photo")
        widgets = {
            "full_name": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "phone": forms.TextInput(
                attrs={"class": INPUT_CLASS, "inputmode": "numeric", "placeholder": "09xxxxxxxxx"}
            ),
            "biography": forms.Textarea(
                attrs={"class": INPUT_CLASS + " h-auto min-h-[132px] py-4", "rows": 5}
            ),
            "resume": forms.FileInput(attrs={"class": INPUT_CLASS, "accept": "application/pdf"}),
            "photo": forms.FileInput(
                attrs={
                    "class": INPUT_CLASS,
                    "accept": "image/jpeg,image/png,image/webp,image/gif",
                }
            ),
        }

    def clean_phone(self):
        return validate_phone_number(self.cleaned_data.get("phone"))

    def clean_resume(self):
        uploaded = self.cleaned_data.get("resume")
        if not uploaded or not hasattr(uploaded, "content_type"):
            return uploaded
        return validate_pdf_upload(uploaded)

    def clean_photo(self):
        uploaded = self.cleaned_data.get("photo")
        if not uploaded or not hasattr(uploaded, "content_type"):
            return uploaded
        return validate_image_upload(uploaded)


class CoachProfileForm(forms.ModelForm):
    """Coaches may edit their own public profile and contact number."""

    class Meta:
        model = User
        fields = ("biography", "profile_picture", "phone")
        widgets = {
            "biography": forms.Textarea(
                attrs={"class": INPUT_CLASS + " h-auto min-h-[132px] py-4", "rows": 5}
            ),
            "profile_picture": forms.FileInput(
                attrs={
                    "class": INPUT_CLASS,
                    "accept": "image/jpeg,image/png,image/webp,image/gif",
                }
            ),
            "phone": forms.TextInput(
                attrs={"class": INPUT_CLASS, "inputmode": "numeric", "placeholder": "09xxxxxxxxx"}
            ),
        }

    def clean_phone(self):
        phone = validate_phone_number(self.cleaned_data.get("phone"))
        if User.objects.filter(phone=phone).exclude(pk=self.instance.pk).exists():
            raise ValidationError(_("این شماره تماس قبلا ثبت شده است."))
        return phone

    def clean_profile_picture(self):
        uploaded = self.cleaned_data.get("profile_picture")
        if not uploaded or not hasattr(uploaded, "content_type"):
            return uploaded
        return validate_image_upload(uploaded)


class CoachResumeProfileForm(forms.ModelForm):
    class Meta:
        model = CoachResumeProfile
        fields = (
            "specialties",
            "experience_years",
            "training_approach",
            "website_url",
            "linkedin_url",
            "telegram_url",
        )
        widgets = {
            "specialties": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": "مثلاً تمرین قدرتی، کاهش وزن"}),
            "experience_years": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": "0", "max": "80"}),
            "training_approach": forms.Textarea(attrs={"class": INPUT_CLASS + " h-auto min-h-[132px] py-4", "rows": 5}),
            "website_url": forms.URLInput(attrs={"class": INPUT_CLASS, "dir": "ltr", "placeholder": "https://example.com"}),
            "linkedin_url": forms.URLInput(attrs={"class": INPUT_CLASS, "dir": "ltr", "placeholder": "https://linkedin.com/in/..."}),
            "telegram_url": forms.URLInput(attrs={"class": INPUT_CLASS, "dir": "ltr", "placeholder": "https://t.me/..."}),
        }

    def clean(self):
        cleaned_data = super().clean()
        for field in ("website_url", "linkedin_url", "telegram_url"):
            value = cleaned_data.get(field)
            if value and not value.lower().startswith(("https://", "http://")):
                self.add_error(field, _("لینک باید با http:// یا https:// شروع شود."))
        return cleaned_data


class CoachResumeEntryForm(forms.ModelForm):
    class Meta:
        model = CoachResumeEntry
        fields = ("kind", "title", "organization", "period_label", "description", "sort_order")
        widgets = {
            "kind": forms.Select(attrs={"class": INPUT_CLASS}),
            "title": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "organization": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "period_label": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": "مثلاً ۱۴۰۰ تا ۱۴۰۳"}),
            "description": forms.Textarea(attrs={"class": INPUT_CLASS + " h-auto min-h-[88px] py-3", "rows": 3}),
            "sort_order": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": "0"}),
        }


CoachResumeEntryFormSet = forms.inlineformset_factory(
    CoachResumeProfile,
    CoachResumeEntry,
    form=CoachResumeEntryForm,
    extra=3,
    can_delete=True,
    max_num=25,
    validate_max=True,
)


class ExerciseSuggestionForm(forms.ModelForm):
    """Coach request for the admin to add a new library movement."""

    class Meta:
        model = ExerciseSuggestion
        fields = ("kind", "name_fa", "name_en", "goal", "image")
        widgets = {
            "kind": forms.Select(attrs={"class": INPUT_CLASS}),
            "name_fa": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "name_en": forms.TextInput(attrs={"class": INPUT_CLASS, "dir": "ltr"}),
            "goal": forms.Textarea(
                attrs={"class": INPUT_CLASS + " h-auto min-h-[120px] py-4", "rows": 4}
            ),
            "image": forms.FileInput(
                attrs={
                    "class": INPUT_CLASS,
                    "accept": "image/jpeg,image/png,image/webp,image/gif",
                }
            ),
        }

    def clean_image(self):
        uploaded = self.cleaned_data.get("image")
        if not uploaded or not hasattr(uploaded, "content_type"):
            return uploaded
        return validate_image_upload(uploaded)
