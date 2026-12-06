from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.db.models import Count, Prefetch
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_GET, require_POST

from pages.models import Profile, get_or_create_profile

from .forms import CommunityGroupForm
from .models import CommunityGroup, GroupJoinRequest, GroupMembership, GroupMessage


MESSAGE_PAGE_SIZE = 40
MESSAGE_POLL_LIMIT = 100
MESSAGE_MAX_LENGTH = 2000


def _city_or_redirect(request):
    city = get_or_create_profile(request.user).city
    if city is None:
        return None, redirect("choose_city")
    return city, None


def _group_for_member(request, slug):
    city, response = _city_or_redirect(request)
    if response:
        return None, None, response
    group = get_object_or_404(CommunityGroup, city=city, slug=slug)
    membership = get_object_or_404(
        GroupMembership.objects.select_related("group", "user"),
        group=group,
        user=request.user,
    )
    return group, membership, None


def _group_for_admin(request, slug):
    group, membership, response = _group_for_member(request, slug)
    if response:
        return None, None, response
    if not membership.is_admin:
        raise PermissionDenied("Group admin access required.")
    return group, membership, None


def _detail_redirect(group):
    return redirect("communities:detail", slug=group.slug)


@login_required
def group_list(request):
    city, response = _city_or_redirect(request)
    if response:
        return response

    viewer_memberships = GroupMembership.objects.filter(user=request.user)
    viewer_requests = GroupJoinRequest.objects.filter(user=request.user)
    groups = list(
        CommunityGroup.objects.filter(city=city)
        .annotate(member_count=Count("memberships"))
        .prefetch_related(
            Prefetch(
                "memberships",
                queryset=viewer_memberships,
                to_attr="viewer_memberships",
            ),
            Prefetch(
                "join_requests",
                queryset=viewer_requests,
                to_attr="viewer_join_requests",
            ),
        )
    )
    for group in groups:
        group.viewer_membership = next(iter(group.viewer_memberships), None)
        group.viewer_join_request = next(iter(group.viewer_join_requests), None)

    return render(request, "communities/group_list.html", {
        "city": city,
        "groups": groups,
    })


@login_required
def group_create(request):
    city, response = _city_or_redirect(request)
    if response:
        return response

    form = CommunityGroupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        group = form.save(commit=False)
        group.city = city
        group.created_by = request.user
        base_slug = slugify(group.name)[:120].strip("-") or "community"
        slug = base_slug
        suffix = 2
        while CommunityGroup.objects.filter(city=city, slug=slug).exists():
            suffix_text = f"-{suffix}"
            slug = f"{base_slug[:120 - len(suffix_text)]}{suffix_text}"
            suffix += 1

        try:
            with transaction.atomic():
                group.slug = slug
                group.save()
                GroupMembership.objects.create(
                    group=group,
                    user=request.user,
                    role=GroupMembership.Role.ADMIN,
                )
        except IntegrityError:
            form.add_error(None, "A group with that name was created at the same time. Please try again.")
        else:
            messages.success(request, f"{group.name} is ready. You're its first admin.")
            return _detail_redirect(group)

    return render(request, "communities/group_create.html", {
        "city": city,
        "form": form,
    })


@login_required
def group_detail(request, slug):
    group, membership, response = _group_for_member(request, slug)
    if response:
        return response
    memberships = list(
        group.memberships.select_related("user").order_by("role", "joined_at")
    )
    pending_requests = []
    if membership.is_admin:
        pending_requests = group.join_requests.filter(
            status=GroupJoinRequest.Status.PENDING,
        ).select_related("user")
    latest_messages = list(
        group.messages.select_related("author").order_by("-id")[:MESSAGE_PAGE_SIZE]
    )
    latest_messages.reverse()
    messages_url = reverse("communities:messages", kwargs={"slug": group.slug})
    message_send_url = reverse("communities:send_message", kwargs={"slug": group.slug})

    return render(request, "communities/group_detail.html", {
        "group": group,
        "membership": membership,
        "memberships": memberships,
        "pending_requests": pending_requests,
        "messages": latest_messages,
        "message_poll_url": messages_url,
        "message_send_url": message_send_url,
        "message_max_length": MESSAGE_MAX_LENGTH,
    })


@login_required
@require_POST
def request_to_join(request, slug):
    city, response = _city_or_redirect(request)
    if response:
        return response
    group = get_object_or_404(CommunityGroup, city=city, slug=slug)
    if GroupMembership.objects.filter(group=group, user=request.user).exists():
        messages.info(request, "You're already a member of this group.")
        return _detail_redirect(group)

    join_request, created = GroupJoinRequest.objects.get_or_create(
        group=group,
        user=request.user,
        defaults={"status": GroupJoinRequest.Status.PENDING},
    )
    if not created and join_request.status != GroupJoinRequest.Status.PENDING:
        join_request.status = GroupJoinRequest.Status.PENDING
        join_request.created_at = timezone.now()
        join_request.save(update_fields=["status", "created_at", "updated_at"])
    messages.success(request, "Your request was sent to the group admins.")
    return redirect("communities:index")


@login_required
@require_POST
def decide_join_request(request, slug, request_id):
    group, _, response = _group_for_admin(request, slug)
    if response:
        return response
    action = request.POST.get("action")
    if action not in {"approve", "decline"}:
        messages.error(request, "Choose whether to approve or decline this request.")
        return _detail_redirect(group)

    with transaction.atomic():
        join_request = get_object_or_404(
            GroupJoinRequest.objects.select_for_update(),
            pk=request_id,
            group=group,
        )
        if join_request.status != GroupJoinRequest.Status.PENDING:
            messages.info(request, "This join request has already been reviewed.")
            return _detail_redirect(group)

        if action == "approve":
            if not Profile.objects.filter(user=join_request.user, city=group.city).exists():
                messages.error(
                    request,
                    f"{join_request.user.username} must select {group.city.name} again before joining.",
                )
                return _detail_redirect(group)
            GroupMembership.objects.get_or_create(
                group=group,
                user=join_request.user,
                defaults={"role": GroupMembership.Role.MEMBER},
            )
            join_request.status = GroupJoinRequest.Status.APPROVED
            messages.success(request, f"{join_request.user.username} joined the group.")
        else:
            join_request.status = GroupJoinRequest.Status.DECLINED
            messages.success(request, "Join request declined.")
        join_request.save(update_fields=["status", "updated_at"])
    return _detail_redirect(group)


@login_required
@require_POST
def add_member(request, slug):
    group, _, response = _group_for_admin(request, slug)
    if response:
        return response
    username = request.POST.get("username", "").strip()
    user = User.objects.filter(
        username__iexact=username,
        is_active=True,
    ).first()
    if not user:
        messages.error(request, "No active account matches that username.")
        return _detail_redirect(group)
    if user.pk == request.user.pk:
        messages.error(request, "You're already in this group.")
        return _detail_redirect(group)
    if not Profile.objects.filter(user=user, city=group.city).exists():
        messages.error(request, f"{user.username} must select {group.city.name} as their city first.")
        return _detail_redirect(group)
    _, created = GroupMembership.objects.get_or_create(
        group=group,
        user=user,
        defaults={"role": GroupMembership.Role.MEMBER},
    )
    GroupJoinRequest.objects.filter(
        group=group,
        user=user,
        status=GroupJoinRequest.Status.PENDING,
    ).update(status=GroupJoinRequest.Status.APPROVED)
    if created:
        messages.success(request, f"{user.username} was added to the group.")
    else:
        messages.info(request, f"{user.username} is already a member.")
    return _detail_redirect(group)


@login_required
@require_POST
def update_member_role(request, slug, user_id):
    group, _, response = _group_for_admin(request, slug)
    if response:
        return response
    target = get_object_or_404(GroupMembership, group=group, user_id=user_id)
    role = request.POST.get("role")
    if role not in GroupMembership.Role.values:
        messages.error(request, "Choose a valid group role.")
        return _detail_redirect(group)
    if target.user_id == group.created_by_id and role != GroupMembership.Role.ADMIN:
        messages.error(request, "The group creator must remain an admin.")
        return _detail_redirect(group)
    if target.role == GroupMembership.Role.ADMIN and role != target.role:
        if not group.memberships.filter(role=GroupMembership.Role.ADMIN).exclude(pk=target.pk).exists():
            messages.error(request, "A group must always have at least one admin.")
            return _detail_redirect(group)
    if target.role != role:
        target.role = role
        target.save(update_fields=["role"])
        messages.success(request, f"{target.user.username}'s role was updated.")
    return _detail_redirect(group)


@login_required
@require_POST
def remove_member(request, slug, user_id):
    group, _, response = _group_for_admin(request, slug)
    if response:
        return response
    target = get_object_or_404(GroupMembership, group=group, user_id=user_id)
    if target.user_id == group.created_by_id:
        messages.error(request, "The group creator cannot be removed.")
        return _detail_redirect(group)
    if target.is_admin and not group.memberships.filter(
        role=GroupMembership.Role.ADMIN,
    ).exclude(pk=target.pk).exists():
        messages.error(request, "A group must always have at least one admin.")
        return _detail_redirect(group)
    target_username = target.user.username
    target.delete()
    messages.success(request, f"{target_username} was removed from the group.")
    return _detail_redirect(group)


@login_required
@require_POST
def transfer_ownership(request, slug):
    group, _, response = _group_for_admin(request, slug)
    if response:
        return response
    if group.created_by_id != request.user.pk:
        raise PermissionDenied("Only the group creator can transfer ownership.")
    target = get_object_or_404(
        GroupMembership.objects.select_related("user"),
        group=group,
        user_id=request.POST.get("user_id"),
    )
    if target.user_id == request.user.pk:
        messages.error(request, "Choose another member to transfer ownership.")
        return _detail_redirect(group)
    with transaction.atomic():
        target.role = GroupMembership.Role.ADMIN
        target.save(update_fields=["role"])
        group.created_by = target.user
        group.save(update_fields=["created_by", "updated_at"])
    messages.success(request, f"Group ownership was transferred to {target.user.username}.")
    return _detail_redirect(group)


@login_required
@require_POST
def leave_group(request, slug):
    group, membership, response = _group_for_member(request, slug)
    if response:
        return response
    if membership.user_id == group.created_by_id:
        messages.error(request, "Transfer group ownership before you leave.")
        return _detail_redirect(group)
    if membership.is_admin and not group.memberships.filter(
        role=GroupMembership.Role.ADMIN,
    ).exclude(pk=membership.pk).exists():
        messages.error(request, "Assign another admin before you leave this group.")
        return _detail_redirect(group)
    membership.delete()
    messages.success(request, f"You left {group.name}.")
    return redirect("communities:index")


@login_required
@require_GET
def group_messages(request, slug):
    group, _, response = _group_for_member(request, slug)
    if response:
        return response
    raw_after_id = request.GET.get("after_id")
    if raw_after_id is None:
        query = group.messages.select_related("author").order_by("-id")[:MESSAGE_PAGE_SIZE]
        messages_page = list(query)
        messages_page.reverse()
    else:
        try:
            after_id = int(raw_after_id)
        except ValueError:
            return JsonResponse({"error": "after_id must be a non-negative message ID."}, status=400)
        if after_id < 0:
            return JsonResponse({"error": "after_id must be a non-negative message ID."}, status=400)
        messages_page = list(
            group.messages.filter(pk__gt=after_id)
            .select_related("author")
            .order_by("id")[:MESSAGE_POLL_LIMIT]
        )
    return JsonResponse({
        "messages": [
            {
                "id": item.pk,
                "author": item.author.username if item.author else "Former member",
                "content": item.content,
                "created_at": item.created_at.isoformat(),
            }
            for item in messages_page
        ],
    })


@login_required
@require_POST
def send_message(request, slug):
    group, _, response = _group_for_member(request, slug)
    if response:
        return response
    content = request.POST.get("content", "").strip()
    if not content:
        return JsonResponse({"error": "Write a message before sending."}, status=400)
    if len(content) > MESSAGE_MAX_LENGTH:
        return JsonResponse({
            "error": f"Messages must be {MESSAGE_MAX_LENGTH} characters or fewer."
        }, status=400)
    item = GroupMessage.objects.create(
        group=group,
        author=request.user,
        content=content,
    )
    wants_json = "application/json" in request.headers.get("Accept", "")
    if wants_json:
        return JsonResponse({
            "message": {
                "id": item.pk,
                "author": request.user.username,
                "content": item.content,
                "created_at": item.created_at.isoformat(),
            },
        }, status=201)
    messages.success(request, "Message sent.")
    return _detail_redirect(group)
