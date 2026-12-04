
from django import forms
from django.db.models import Q
from django.utils import timezone
from .models import ShowTime


class BookingForm(forms.Form):
    selected_seats = forms.CharField(required=True, widget=forms.HiddenInput())
    showtime = forms.ModelChoiceField(
        queryset=ShowTime.objects.none(),
        label="Select Show"
    )

    guest_name = forms.CharField(
        max_length=150,
        label="Your Name"
    )

    guest_email = forms.EmailField(
        label="Email Address"
    )

    total_tickets = forms.IntegerField(
        min_value=1,
        max_value=10,
        initial=1,
        label="Number of Tickets"
    )

    def __init__(self, *args, movie=None, owner_token=None, **kwargs):
        super().__init__(*args, **kwargs)

        if movie is not None:
            today = timezone.localdate()
            local_time = timezone.localtime().time().replace(tzinfo=None)
            bookable = Q(available_seats__gt=0)
            if owner_token:
                bookable |= Q(
                    seat_reservations__owner_token=owner_token,
                    seat_reservations__status="reserved",
                    seat_reservations__booking__isnull=True,
                    seat_reservations__reserved_until__gt=timezone.now(),
                )
            self.fields["showtime"].queryset = (
                ShowTime.objects.filter(movie=movie).filter(bookable)
                .filter(Q(show_date__gt=today) | Q(show_date=today, show_time__gt=local_time))
                .select_related("theater", "theater__city")
                .distinct()
                .order_by("show_date", "show_time", "theater__name")
            )

from django.forms import ModelForm
from .models import MovieReview


class MovieReviewForm(ModelForm):
    class Meta:
        model = MovieReview
        fields = ("rating", "title", "body")
        widgets = {
            "rating": forms.Select(attrs={"class": "review-input"}),
            "title": forms.TextInput(attrs={"class": "review-input", "placeholder": "Review title (optional)"}),
            "body": forms.Textarea(attrs={"class": "review-input", "rows": 5, "placeholder": "Share your experience..."}),
        }

    def clean_body(self):
        body = self.cleaned_data["body"].strip()
        if len(body) < 10:
            raise forms.ValidationError("Please write at least 10 characters in your review.")
        return body

from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth import get_user_model


class CinebookRegistrationForm(UserCreationForm):
    email = forms.EmailField(required=True, label="Email address")

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ("username", "email", "password1", "password2")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if get_user_model().objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"]
        if commit:
            user.save()
        return user
