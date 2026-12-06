from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from pages.models import City, Profile

from .models import CommunityGroup, GroupJoinRequest, GroupMembership, GroupMessage


class CommunityGroupTests(TestCase):
    def setUp(self):
        self.city = City.objects.create(name="Test City", slug="test-city")
        self.other_city = City.objects.create(name="Other City", slug="other-city")
        self.creator = self.make_user("creator", self.city)
        self.member = self.make_user("member", self.city)
        self.group = self.make_group()

    def make_user(self, username, city):
        user = User.objects.create_user(username=username, password="test-password")
        Profile.objects.create(user=user, city=city, display_name=username)
        return user

    def make_group(self):
        group = CommunityGroup.objects.create(
            city=self.city,
            name="Chess Club",
            slug="chess-club",
            description="A local chess group.",
            created_by=self.creator,
        )
        GroupMembership.objects.create(
            group=group,
            user=self.creator,
            role=GroupMembership.Role.ADMIN,
        )
        return group

    def login(self, user):
        self.client.force_login(user)

    def test_creation_makes_creator_an_admin(self):
        self.login(self.member)

        response = self.client.post(
            reverse("communities:create"),
            {"name": "Friday Football", "description": "Weekly local games."},
        )

        group = CommunityGroup.objects.get(name="Friday Football")
        self.assertRedirects(response, reverse("communities:detail", args=[group.slug]))
        self.assertTrue(
            GroupMembership.objects.filter(
                group=group,
                user=self.member,
                role=GroupMembership.Role.ADMIN,
            ).exists()
        )

    def test_group_directory_is_scoped_to_selected_city(self):
        CommunityGroup.objects.create(
            city=self.other_city,
            name="Other chess club",
            slug="other-chess-club",
            description="Not in the viewer's city.",
            created_by=self.member,
        )
        self.login(self.member)

        response = self.client.get(reverse("communities:index"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.group.name)
        self.assertNotContains(response, "Other chess club")

    def test_join_request_and_admin_approval_add_member(self):
        self.login(self.member)
        response = self.client.post(
            reverse("communities:request_to_join", args=[self.group.slug]),
        )
        self.assertRedirects(response, reverse("communities:index"))
        join_request = GroupJoinRequest.objects.get(group=self.group, user=self.member)
        self.assertEqual(join_request.status, GroupJoinRequest.Status.PENDING)

        self.login(self.creator)
        response = self.client.post(
            reverse(
                "communities:decide_request",
                args=[self.group.slug, join_request.pk],
            ),
            {"action": "approve"},
        )

        self.assertRedirects(
            response,
            reverse("communities:detail", args=[self.group.slug]),
        )
        join_request.refresh_from_db()
        self.assertEqual(join_request.status, GroupJoinRequest.Status.APPROVED)
        self.assertTrue(
            GroupMembership.objects.filter(group=self.group, user=self.member).exists()
        )

    def test_join_request_cannot_be_approved_after_user_changes_city(self):
        join_request = GroupJoinRequest.objects.create(
            group=self.group,
            user=self.member,
        )
        Profile.objects.filter(user=self.member).update(city=self.other_city)
        self.login(self.creator)

        response = self.client.post(
            reverse(
                "communities:decide_request",
                args=[self.group.slug, join_request.pk],
            ),
            {"action": "approve"},
        )

        self.assertRedirects(
            response,
            reverse("communities:detail", args=[self.group.slug]),
        )
        join_request.refresh_from_db()
        self.assertEqual(join_request.status, GroupJoinRequest.Status.PENDING)
        self.assertFalse(
            GroupMembership.objects.filter(group=self.group, user=self.member).exists()
        )

    def test_only_members_can_read_group_and_chat(self):
        outsider = self.make_user("outsider", self.city)
        self.login(outsider)

        detail_response = self.client.get(
            reverse("communities:detail", args=[self.group.slug]),
        )
        messages_response = self.client.get(
            reverse("communities:messages", args=[self.group.slug]),
        )
        send_response = self.client.post(
            reverse("communities:send_message", args=[self.group.slug]),
            {"content": "This should not be visible."},
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(detail_response.status_code, 404)
        self.assertEqual(messages_response.status_code, 404)
        self.assertEqual(send_response.status_code, 404)
        self.assertFalse(GroupMessage.objects.exists())

    def test_member_can_send_and_poll_chat_messages(self):
        GroupMembership.objects.create(
            group=self.group,
            user=self.member,
            role=GroupMembership.Role.MEMBER,
        )
        self.login(self.member)

        response = self.client.post(
            reverse("communities:send_message", args=[self.group.slug]),
            {"content": "  Hello, everyone!  "},
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["message"]["content"], "Hello, everyone!")
        message = GroupMessage.objects.get(group=self.group)
        poll_response = self.client.get(
            reverse("communities:messages", args=[self.group.slug]),
            {"after_id": 0},
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(poll_response.status_code, 200)
        self.assertEqual(poll_response.json()["messages"][0]["id"], message.pk)
        self.assertEqual(poll_response.json()["messages"][0]["author"], self.member.username)

    def test_invalid_message_cursor_and_empty_message_are_rejected(self):
        GroupMembership.objects.create(
            group=self.group,
            user=self.member,
            role=GroupMembership.Role.MEMBER,
        )
        self.login(self.member)

        bad_cursor_response = self.client.get(
            reverse("communities:messages", args=[self.group.slug]),
            {"after_id": "-1"},
            HTTP_ACCEPT="application/json",
        )
        empty_message_response = self.client.post(
            reverse("communities:send_message", args=[self.group.slug]),
            {"content": "  "},
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(bad_cursor_response.status_code, 400)
        self.assertEqual(empty_message_response.status_code, 400)
        self.assertFalse(GroupMessage.objects.exists())

    def test_creator_and_last_admin_cannot_be_removed_or_demoted(self):
        self.login(self.creator)

        demote_response = self.client.post(
            reverse(
                "communities:update_role",
                args=[self.group.slug, self.creator.pk],
            ),
            {"role": GroupMembership.Role.MEMBER},
        )
        remove_response = self.client.post(
            reverse(
                "communities:remove_member",
                args=[self.group.slug, self.creator.pk],
            ),
        )

        self.assertEqual(demote_response.status_code, 302)
        self.assertEqual(remove_response.status_code, 302)
        creator_membership = GroupMembership.objects.get(
            group=self.group,
            user=self.creator,
        )
        self.assertEqual(creator_membership.role, GroupMembership.Role.ADMIN)
        self.assertTrue(creator_membership.user_id == self.group.created_by_id)

    def test_owner_can_transfer_ownership_and_then_leave(self):
        GroupMembership.objects.create(
            group=self.group,
            user=self.member,
            role=GroupMembership.Role.MEMBER,
        )
        self.login(self.creator)

        transfer_response = self.client.post(
            reverse("communities:transfer_ownership", args=[self.group.slug]),
            {"user_id": self.member.pk},
        )

        self.assertRedirects(
            transfer_response,
            reverse("communities:detail", args=[self.group.slug]),
        )
        self.group.refresh_from_db()
        self.assertEqual(self.group.created_by_id, self.member.pk)
        self.assertTrue(
            GroupMembership.objects.filter(
                group=self.group,
                user=self.member,
                role=GroupMembership.Role.ADMIN,
            ).exists()
        )
        leave_response = self.client.post(
            reverse("communities:leave", args=[self.group.slug]),
        )
        self.assertRedirects(leave_response, reverse("communities:index"))
        self.assertFalse(
            GroupMembership.objects.filter(
                group=self.group,
                user=self.creator,
            ).exists()
        )

    def test_non_admin_cannot_manage_members(self):
        GroupMembership.objects.create(
            group=self.group,
            user=self.member,
            role=GroupMembership.Role.MEMBER,
        )
        self.login(self.member)

        response = self.client.post(
            reverse("communities:add_member", args=[self.group.slug]),
            {"username": "outsider"},
        )

        self.assertEqual(response.status_code, 403)
