"""Main integration support for Review Bot."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import TYPE_CHECKING

from django.contrib.auth.models import User
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _
from djblets.extensions.hooks import SignalHook
from reviewboard.admin.server import get_server_url
from reviewboard.diffviewer.models import DiffSet
from reviewboard.integrations.base import Integration
from reviewboard.integrations.models import IntegrationConfig
from reviewboard.reviews.models import StatusUpdate
from reviewboard.reviews.signals import (review_request_published,
                                         status_update_request_run)
from reviewboard.scmtools.models import Repository

from reviewbotext.compat.logs import log_timed
from reviewbotext.forms import ReviewBotConfigForm
from reviewbotext.models import Tool

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from typing import Any

    from djblets.integrations.models import BaseIntegrationConfig
    from reviewboard.changedescs.models import ChangeDescription
    from reviewboard.reviews.models import ReviewRequest
    from typelets.funcs import KwargsDict
    from typelets.json import JSONDictImmutable


logger = logging.getLogger(__name__)


class ReviewBotIntegration(Integration):
    """The integration for Review Bot.

    Each integration configuration corresponds to a tool that will be run when
    some conditions match.
    """

    name = 'Review Bot'
    description = _('Performs automated analysis and review on code changes.')
    config_form_cls = ReviewBotConfigForm

    def initialize(self) -> None:
        """Initialize the integration hooks."""
        SignalHook(self, review_request_published,
                   self._on_review_request_published)
        SignalHook(self, status_update_request_run,
                   self._on_status_update_request_run)

    @cached_property
    def icon_static_urls(self) -> Mapping[str, str]:
        """The icons used for the integration.

        Returns:
            dict:
            A mapping of the icon static URLs.
        """
        from reviewbotext.extension import ReviewBotExtension

        extension = ReviewBotExtension.instance

        return {
            '1x': extension.get_static_url('images/reviewbot.png'),
            '2x': extension.get_static_url('images/reviewbot@2x.png'),
        }

    def _get_matching_configs(
        self,
        review_request: ReviewRequest,
        service_id: (str | None) = None,
    ) -> Iterator[tuple[BaseIntegrationConfig,
                        Tool,
                        Mapping[str, Any],
                        Mapping[str, Any]]]:
        """Return the matching configurations for a review request.

        Args:
            review_request (reviewboard.reviews.models.ReviewRequest):
                The review request to get Review Bot configurations for.

            service_id (str, optional):
                A service ID to filter for.

        Yields:
            tuple:
            A 4-tuple of the following:

            * The config instance.
            * The tool model to use (:py:class:`reviewbotext.models.Tool`)
            * The tool options (:py:class:`dict`). This contains the matching
              configuration's settings specific to the tool.
            * The review settings (:py:class:`dict`). This contains settings
              common to all integration configurations.

            The tool options dictionary contains the matching configuration's
            settings specific to the tool.
        """
        matching_configs = [
            config
            for config in self.get_configs(review_request.local_site)
            if config.match_conditions(form_cls=self.config_form_cls,
                                       review_request=review_request)
        ]

        for config in matching_configs:
            if (service_id is not None and
                'reviewbot.%s' % config.id != service_id):
                continue

            tool_id = config.settings.get('tool')

            try:
                tool = Tool.objects.get(pk=tool_id)
            except Tool.DoesNotExist:
                logger.error('Skipping Review Bot integration config %s (%s) '
                             'because Tool with pk=%s does not exist.',
                             config.name, config.pk, tool_id)
                continue

            review_settings = {
                'comment_unmodified': config.settings.get(
                    'comment_on_unmodified_code',
                    ReviewBotConfigForm.COMMENT_ON_UNMODIFIED_CODE_DEFAULT),
                'max_comments': config.settings.get(
                    'max_comments',
                    ReviewBotConfigForm.MAX_COMMENTS_DEFAULT),
                'notify_owner_only': config.settings.get(
                    'notify_owner_only',
                    ReviewBotConfigForm.NOTIFY_OWNER_ONLY_DEFAULT),
                'open_issues': config.settings.get(
                    'open_issues',
                    ReviewBotConfigForm.OPEN_ISSUES_DEFAULT),
                'run_manually': config.settings.get(
                    'run_manually',
                    ReviewBotConfigForm.RUN_MANUALLY_DEFAULT),
            }

            try:
                tool_options = json.loads(
                    config.settings.get('tool_options', '{}'))
            except Exception as e:
                logger.exception('Failed to parse tool_options for Review '
                                 'Bot integration config %s (%d): %s',
                                 config.name, config.pk, e)
                tool_options = {}

            yield config, tool, tool_options, review_settings

    def _on_review_request_published(
        self,
        user: User,
        review_request: ReviewRequest,
        changedesc: (ChangeDescription | None) = None,
        **kwargs,
    ) -> None:
        """Handle when a review request is published.

        Args:
            user (django.contrib.auth.models.User):
                The user who published the review request.

            review_request (reviewboard.reviews.models.review_request.
                            ReviewRequest):
                The review request that was published.

            changedesc (reviewboard.changedescs.models.ChangeDescription,
                        optional):
                The change description associated with the publish, if any.

            **kwargs (dict):
                Ignored keyword arguments from the signal.
        """
        review_request_id = review_request.get_display_id()
        diffset = review_request.get_latest_diffset()

        if not diffset:
            return

        if changedesc is not None:
            # If this was an update to a review request, make sure that there
            # was a diff update in it. Otherwise, Review Bot doesn't care,
            # since Review Bot only deals with diffs.
            fields_changed = changedesc.fields_changed

            if ('diff' not in fields_changed or
                'added' not in fields_changed['diff']):
                return

        from reviewbotext.extension import ReviewBotExtension
        extension = ReviewBotExtension.instance
        assert isinstance(extension, ReviewBotExtension)

        matching_configs = self._get_matching_configs(review_request)

        server_url = get_server_url(local_site=review_request.local_site)

        # TODO: This creates a new session entry. We should figure out a better
        # way for Review Bot workers to authenticate to the server.
        session = extension.login_user()
        celery = extension.celery

        user = extension.user

        for config, tool, tool_options, review_settings in matching_configs:
            assert isinstance(config, IntegrationConfig)

            # Use the config ID rather than the tool name because it is unique
            # and unchanging. This allows us to find other status updates from
            # the same tool config.
            service_id = f'reviewbot.{config.pk}'

            if config.settings.get('drop_old_issues'):
                self._drop_old_issues(user, service_id, review_request)

            status_update = StatusUpdate(
                service_id=service_id,
                summary=tool.name,
                review_request=review_request,
                change_description=changedesc,
                state=StatusUpdate.PENDING,
                timeout=tool.timeout,
                user=user)
            status_update.extra_data['can_retry'] = True

            if review_settings['run_manually']:
                status_update.description = 'waiting to run.'
                status_update.state = StatusUpdate.NOT_YET_RUN
                status_update.save()
            else:
                status_update.save()

                repository = review_request.repository
                assert isinstance(repository, Repository)

                queue = self._get_run_tool_queue(
                    tool=tool,
                    repository=repository,
                )

                run_tool_kwargs = self._get_run_tool_kwargs(
                    diffset=diffset,
                    repository=repository,
                    review_request_id=review_request_id,
                    review_settings=review_settings,
                    server_url=server_url,
                    session=session,
                    status_update=status_update,
                    tool_options=tool_options,
                    user=user,
                )

                with log_timed(f'Sending automatic run task to Review Bot '
                               f'queue {queue} for review request '
                               f'{review_request.pk}, diff revision '
                               f'{diffset.revision}, status update ID '
                               f'{status_update.pk}',
                               logger=logger):
                    celery.send_task(
                        'reviewbot.tasks.RunTool',
                        kwargs=run_tool_kwargs,
                        queue=queue,
                    )

    def _drop_old_issues(
        self,
        user: User,
        service_id: str,
        review_request: ReviewRequest,
    ) -> None:
        """Drop old issues associated with the given tool config.

        Args:
            user (django.contrib.auth.models.User):
                The Review Bot user.

            service_id (str):
                The service ID set on the status update objects.

            review_request (reviewboard.reviews.models.ReviewRequest):
                The review request that Review Bot is currently checking.
        """
        status_updates = (
            StatusUpdate.objects.all()
            .filter(user=user,
                    service_id=service_id,
                    review_request=review_request)
            .exclude(review__isnull=True)
            .select_related('review')
        )

        for update in status_updates:
            update.drop_open_issues()

    def _on_status_update_request_run(
        self,
        status_update: StatusUpdate,
        **kwargs,
    ) -> None:
        """Handle a request to run or rerun a tool.

        Args:
            status_update (reviewboard.reviews.models.StatusUpdate):
                The status update for the tool that should be run.

            **kwargs (dict):
                Any additional keyword arguments.
        """
        service_id = status_update.service_id

        if not service_id.startswith('reviewbot.'):
            # Ignore anything that's not Review Bot.
            return

        review_request = status_update.review_request
        matching_configs = list(self._get_matching_configs(
            review_request, service_id=service_id))

        if not matching_configs:
            # While the service ID indentified status_update as coming from
            # Review Bot, it doesn't match any active configs, so there's
            # nothing we can do.
            return

        server_url = get_server_url(local_site=review_request.local_site)

        from reviewbotext.extension import ReviewBotExtension
        extension = ReviewBotExtension.instance
        assert isinstance(extension, ReviewBotExtension)

        # TODO: This creates a new session entry. We should figure out a better
        # way for Review Bot workers to authenticate to the server.
        session = extension.login_user()
        user = extension.user
        assert isinstance(user, User)

        assert len(matching_configs) == 1
        config, tool, tool_options, review_settings = matching_configs[0]

        assert isinstance(config, IntegrationConfig)

        status_update.description = 'starting...'
        status_update.state = StatusUpdate.PENDING
        status_update.timestamp = datetime.now()
        status_update.save(update_fields=('description', 'state', 'timestamp'))

        repository = review_request.repository
        assert isinstance(repository, Repository)

        changedesc = status_update.change_description

        # If there's a change description associated with the status
        # update, then use the diff from that. Otherwise, choose the first
        # diffset on the review request.
        try:
            if changedesc and 'diff' in changedesc.fields_changed:
                new_diff = changedesc.fields_changed['diff']['added'][0]
                diffset = DiffSet.objects.get(pk=new_diff[2])
            else:
                diffset = DiffSet.objects.filter(
                    history=review_request.diffset_history_id).earliest()
        except DiffSet.DoesNotExist:
            logger.error('Unable to determine diffset when running '
                         'Review Bot tool for status update %d',
                         status_update.pk)
            return

        run_tool_kwargs = self._get_run_tool_kwargs(
            diffset=diffset,
            repository=repository,
            review_request_id=review_request.get_display_id(),
            review_settings=review_settings,
            server_url=server_url,
            session=session,
            status_update=status_update,
            tool_options=tool_options,
            user=user,
        )

        queue = self._get_run_tool_queue(
            tool=tool,
            repository=repository,
        )

        with log_timed(f'Sending manual run task to Review Bot queue {queue} '
                       f'for review request {review_request.pk}, '
                       f'diff revision {diffset.revision}, '
                       f'status update ID {status_update.pk}',
                       logger=logger):
            extension.celery.send_task(
                'reviewbot.tasks.RunTool',
                kwargs=run_tool_kwargs,
                queue=queue)

    def _get_run_tool_kwargs(
        self,
        *,
        diffset: DiffSet,
        repository: Repository,
        review_request_id: int,
        review_settings: JSONDictImmutable,
        server_url: str,
        session: str | None,
        status_update: StatusUpdate,
        tool_options: JSONDictImmutable,
        user: User,
    ) -> KwargsDict:
        """Return keyword arguments for a RunTool task.

        Version Added:
            5.0

        Args:
            diffset (reviewboard.diffviewer.models.DiffSet):
                The diffset being reviewed.

            repository (reviewboard.scmtools.models.Repository):
                The repository that owns the DiffSet.

            review_request_id (int):
                The display ID of the review request.

            review_settings (dict):
                The configured review settings to pass to the task.

            server_url (str):
                The URL to this Review Board server.

            session (str):
                The session ID for authentication to the API.

            status_update (reviewboard.reviews.models.StatusUpdate):
                The status update representing this task.

            tool_options (dict):
                The options configured for the tool.

            user (django.contrib.auth.models.User):
                The user being used to communicate with Review Board.

        Returns:
            dict:
            The keyword arguments for the task.
        """
        return {
            'base_commit_id': diffset.base_commit_id,
            'diff_revision': diffset.revision,
            'repository_name': repository.name,
            'review_request_id': review_request_id,
            'review_settings': review_settings,
            'server_url': server_url,
            'session': session,
            'status_update_id': status_update.pk,
            'tool_options': tool_options,
            'username': user.username,
        }

    def _get_run_tool_queue(
        self,
        *,
        repository: Repository,
        tool: Tool,
    ) -> str:
        """Return a queue name for a tool.

        Version Added:
            5.0

        Args:
            repository (reviewboard.scmtools.models.Repository):
                The repository the change will be tested against.

            tool (reviewbotext.models.Tool):
                The Review Bot tool being run.

        Returns:
            str:
            The resulting queue name.
        """
        queue = f'{tool.entry_point}.{tool.version}'

        if tool.working_directory_required:
            queue = f'{queue}.{repository.name}'

        return queue
