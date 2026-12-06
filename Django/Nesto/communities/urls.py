from django.urls import path

from . import views

app_name = "communities"

urlpatterns = [
    path("", views.group_list, name="index"),
    path("new/", views.group_create, name="create"),
    path("<slug:slug>/", views.group_detail, name="detail"),
    path("<slug:slug>/join/", views.request_to_join, name="request_to_join"),
    path("<slug:slug>/leave/", views.leave_group, name="leave"),
    path("<slug:slug>/messages/", views.group_messages, name="messages"),
    path("<slug:slug>/messages/send/", views.send_message, name="send_message"),
    path("<slug:slug>/members/add/", views.add_member, name="add_member"),
    path("<slug:slug>/transfer-ownership/", views.transfer_ownership, name="transfer_ownership"),
    path("<slug:slug>/members/<int:user_id>/role/", views.update_member_role, name="update_role"),
    path("<slug:slug>/members/<int:user_id>/remove/", views.remove_member, name="remove_member"),
    path(
        "<slug:slug>/requests/<int:request_id>/",
        views.decide_join_request,
        name="decide_request",
    ),
]
