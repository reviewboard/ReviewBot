"""Unit tests for reviewbotext.integration.

Version Added:
    5.0
"""

from __future__ import annotations

import kgb
from django.contrib.auth.models import User
from reviewboard.admin.server import get_server_url
from reviewboard.reviews.models import StatusUpdate

from reviewbotext.tests.testcase import TestCase


class ReviewBotIntegrationTests(kgb.SpyAgency, TestCase):
    """Unit tests for ReviewBotIntegration."""

    fixtures = ['test_users', 'test_scmtools']

    def setUp(self) -> None:
        """Set up state for the test.

        This will set up some initial user state in the extension's
        settings and spy on both login and task sending operations.
        """
        super().setUp()

        extension = self.extension

        user = User.objects.get(username='doc')
        extension.settings['user'] = user.pk

        self.reviewbot_user = user

        self.spy_on(extension.login_user,
                    op=kgb.SpyOpReturn('test-session'))
        self.spy_on(extension.celery.send_task,
                    op=kgb.SpyOpReturn(None))

    def test_get_matching_configs(self) -> None:
        """Testing ReviewBotIntegration._get_matching_configs"""
        review_request = self.create_review_request()

        tool = self.get_or_create_tool()
        config = self.create_integration_config(tool_id=tool.pk)

        self.assertEqual(
            list(self.integration._get_matching_configs(review_request)),
            [
                (
                    config,
                    tool,
                    {},
                    {
                        'comment_unmodified': False,
                        'max_comments': 30,
                        'notify_owner_only': False,
                        'open_issues': True,
                        'run_manually': False,
                    },
                ),
            ],
        )

    def test_get_matching_configs_with_missing_tool(self) -> None:
        """Testing ReviewBotIntegration._get_matching_configs with a config
        specifying a tool that does not exist
        """
        review_request = self.create_review_request()

        tool = self.get_or_create_tool()
        config = self.create_integration_config(tool_id=tool.pk)
        self.create_integration_config(tool_id=tool.pk + 1000)

        with self.assertLogs() as logs:
            configs = list(self.integration._get_matching_configs(
                review_request,
            ))

        self.assertEqual(
            configs,
            [
                (
                    config,
                    tool,
                    {},
                    {
                        'comment_unmodified': False,
                        'max_comments': 30,
                        'notify_owner_only': False,
                        'open_issues': True,
                        'run_manually': False,
                    },
                ),
            ],
        )

        self.assertEqual(
            logs.output,
            [
                'ERROR:reviewbotext.integration:Skipping Review Bot '
                'integration config Config for Review Bot tool 1001 (2) '
                'because Tool with pk=1001 does not exist.',
            ],
        )

    def test_get_matching_configs_without_tool_setting(self) -> None:
        """Testing ReviewBotIntegration._get_matching_configs with a config
        without a tool set
        """
        review_request = self.create_review_request()

        self.create_integration_config(tool_id=None)

        self.assertEqual(
            list(self.integration._get_matching_configs(review_request)),
            [],
        )

    def test_get_run_tool_kwargs(self) -> None:
        """Testing ReviewBotIntegration._get_run_tool_kwargs"""
        review_request = self.create_review_request(create_repository=True)
        diffset = self.create_diffset(
            review_request,
            base_commit_id='abc123',
        )
        status_update = self.create_status_update(review_request)

        repository = review_request.repository
        assert repository is not None

        run_tool_kwargs = self.integration._get_run_tool_kwargs(
            diffset=diffset,
            repository=repository,
            review_request_id=review_request.get_display_id(),
            review_settings={
                'max_comments': 10,
            },
            server_url='https://example.com/',
            session='test-session',
            status_update=status_update,
            tool_options={
                'option': 'value',
            },
            user=self.reviewbot_user,
        )

        self.assertEqual(
            run_tool_kwargs,
            {
                'base_commit_id': 'abc123',
                'diff_revision': 1,
                'repository_name': 'Test Repo',
                'review_request_id': review_request.get_display_id(),
                'review_settings': {
                    'max_comments': 10,
                },
                'server_url': 'https://example.com/',
                'session': 'test-session',
                'status_update_id': status_update.pk,
                'tool_options': {
                    'option': 'value',
                },
                'username': 'doc',
            })

    def test_get_run_tool_queue(self) -> None:
        """Testing ReviewBotIntegration._get_run_tool_queue"""
        repository = self.create_repository()
        tool = self.get_or_create_tool()

        run_tool_queue = self.integration._get_run_tool_queue(
            repository=repository,
            tool=tool,
        )

        self.assertEqual(run_tool_queue, 'test-tool.1.0')

    def test_get_run_tool_queue_with_working_directory_required(
        self,
    ) -> None:
        """Testing ReviewBotIntegration._get_run_tool_queue with
        working_directory_required
        """
        repository = self.create_repository()

        tool = self.get_or_create_tool()
        tool.working_directory_required = True
        tool.save(update_fields=('working_directory_required',))

        run_tool_queue = self.integration._get_run_tool_queue(
            repository=repository,
            tool=tool,
        )

        self.assertEqual(run_tool_queue, 'test-tool.1.0.Test Repo')

    def test_on_review_request_published(self) -> None:
        """Testing ReviewBotIntegration._on_review_request_published sends
        a RunTool task
        """
        review_request = self.create_review_request(create_repository=True)
        diffset = self.create_diffset(
            review_request,
            base_commit_id='abc123',
        )

        tool = self.get_or_create_tool()
        config = self.create_integration_config(tool_id=tool.pk)

        # Trigger the published signal.
        self.integration._on_review_request_published(
            user=review_request.submitter,
            review_request=review_request,
        )

        # Check that the StatusUpdate has the new state.
        status_update = StatusUpdate.objects.get(review_request=review_request)
        self.assertEqual(status_update.service_id, f'reviewbot.{config.pk}')
        self.assertEqual(status_update.state, StatusUpdate.PENDING)

        # And that the task was sent.
        self.assertSpyCalledOnceWith(
            self.extension.celery.send_task,
            'reviewbot.tasks.RunTool',
            kwargs={
                'base_commit_id': 'abc123',
                'diff_revision': diffset.revision,
                'repository_name': 'Test Repo',
                'review_request_id': review_request.get_display_id(),
                'review_settings': {
                    'comment_unmodified': False,
                    'max_comments': 30,
                    'notify_owner_only': False,
                    'open_issues': True,
                    'run_manually': False,
                },
                'server_url': get_server_url(),
                'session': 'test-session',
                'status_update_id': status_update.pk,
                'tool_options': {},
                'username': 'doc',
            },
            queue='test-tool.1.0',
        )

    def test_on_review_request_published_without_matching_configs(
        self,
    ) -> None:
        """Testing ReviewBotIntegration._on_review_request_published without
        matching configurations
        """
        review_request = self.create_review_request(create_repository=True)
        self.create_diffset(review_request)

        # Trigger the published signal.
        self.integration._on_review_request_published(
            user=review_request.submitter,
            review_request=review_request,
        )

        # There shouldn't be any StatusUpdates or tool calls.
        self.assertFalse(
            StatusUpdate.objects
            .filter(review_request=review_request)
            .exists()
        )
        self.assertSpyNotCalled(self.extension.celery.send_task)

    def test_on_status_update_request_run(self) -> None:
        """Testing ReviewBotIntegration._on_status_update_request_run sends
        a RunTool task
        """
        review_request = self.create_review_request(create_repository=True)
        diffset = self.create_diffset(review_request,
                                      base_commit_id='abc123')

        tool = self.get_or_create_tool()
        tool.working_directory_required = True
        tool.save(update_fields=('working_directory_required',))

        config = self.create_integration_config(tool_id=tool.pk)

        # Create a StatusUpdate in a not-yet-running state.
        status_update = self.create_status_update(
            review_request,
            service_id=f'reviewbot.{config.pk}',
            state=StatusUpdate.NOT_YET_RUN,
        )

        # Trigger a manual run.
        self.integration._on_status_update_request_run(
            status_update=status_update,
        )

        # Make sure the StatusUpdate is updated in the database.
        status_update.refresh_from_db()
        self.assertEqual(status_update.state, StatusUpdate.PENDING)
        self.assertEqual(status_update.description, 'starting...')

        # And that a task was sent.
        self.assertSpyCalledOnceWith(
            self.extension.celery.send_task,
            'reviewbot.tasks.RunTool',
            kwargs={
                'base_commit_id': 'abc123',
                'diff_revision': diffset.revision,
                'repository_name': 'Test Repo',
                'review_request_id': review_request.get_display_id(),
                'review_settings': {
                    'comment_unmodified': False,
                    'max_comments': 30,
                    'notify_owner_only': False,
                    'open_issues': True,
                    'run_manually': False,
                },
                'server_url': get_server_url(),
                'session': 'test-session',
                'status_update_id': status_update.pk,
                'tool_options': {},
                'username': 'doc',
            },
            queue='test-tool.1.0.Test Repo',
        )
