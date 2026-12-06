from django import forms

from .models import CommunityGroup


class CommunityGroupForm(forms.ModelForm):
    class Meta:
        model = CommunityGroup
        fields = ["name", "description"]
        widgets = {
            "name": forms.TextInput(attrs={
                "class": "field",
                "placeholder": "e.g. Indore Chess Club",
                "maxlength": 100,
                "autocomplete": "off",
            }),
            "description": forms.Textarea(attrs={
                "class": "field",
                "rows": 4,
                "placeholder": "What brings this group together?",
                "maxlength": 2000,
            }),
        }
