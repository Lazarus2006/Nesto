from django.contrib import admin

from .models import CommunityGroup, GroupJoinRequest, GroupMembership, GroupMessage


class GroupMembershipInline(admin.TabularInline):
    model = GroupMembership
    extra = 0


@admin.register(CommunityGroup)
class CommunityGroupAdmin(admin.ModelAdmin):
    list_display = ("name", "city", "created_by", "created_at", "updated_at")
    list_filter = ("city",)
    search_fields = ("name", "description", "created_by__username")
    prepopulated_fields = {"slug": ("name",)}
    inlines = [GroupMembershipInline]


@admin.register(GroupJoinRequest)
class GroupJoinRequestAdmin(admin.ModelAdmin):
    list_display = ("group", "user", "status", "created_at")
    list_filter = ("status", "group__city")
    search_fields = ("group__name", "user__username")


@admin.register(GroupMessage)
class GroupMessageAdmin(admin.ModelAdmin):
    list_display = ("group", "author", "created_at")
    list_filter = ("group__city",)
    search_fields = ("group__name", "author__username", "content")
