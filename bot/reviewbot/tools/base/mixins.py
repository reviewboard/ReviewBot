"""Useful mixins for code checking tools.

Version Added:
    3.0
"""

from __future__ import annotations

import glob
import os
from typing import TYPE_CHECKING

from reviewbot.config import config
from reviewbot.utils.filesystem import chdir
from reviewbot.utils.process import execute
from reviewbot.utils.text import split_comma_separated

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import ClassVar

    from reviewbot.processing.review import Review
    from reviewbot.repositories import BaseRepository
    from reviewbot.tools.base import BaseTool

    _MixinBase = BaseTool
else:
    _MixinBase = object


class FilePatternsFromSettingMixin(_MixinBase):
    """Mixin to set file patterns based on a configured tool setting.

    Subclasses can base file patterns off either a setting representing
    a comma-separated list of file patterns, or a setting representing a
    comma-separated list of file extensions. If both are provided, both will
    be checked, with the file patterns taking precedence over file extensions.

    If neither are provided by the user, the default list of file patterns
    set by the subclass (if any) will be used.

    Version Added:
        3.0
    """

    #: The name of a tool setting for a comma-separated list of extensions.
    #:
    #: Type:
    #:     str
    file_extensions_setting: ClassVar[str | None] = None

    #: The name of a tool setting for a comma-separated list of patterns.
    #:
    #: Type:
    #:     str
    file_patterns_setting: ClassVar[str | None] = None

    #: Whether to include default file patterns in the resulting list.
    #:
    #: Type:
    #:     boolean
    include_default_file_patterns: bool = True

    def __init__(self, **kwargs) -> None:
        """Initialize the tool.

        Args:
            **kwargs (dict):
                Keyword arguments for the tool.
        """
        super().__init__(**kwargs)

        settings = self.settings
        file_patterns: (list[str] | None) = None

        if self.file_patterns_setting:
            value = settings.get(self.file_patterns_setting, '').strip()

            if value:
                file_patterns = split_comma_separated(value)

        if not file_patterns and self.file_extensions_setting:
            value = settings.get(self.file_extensions_setting, '').strip()

            file_patterns = [
                '*.%s' % glob.escape(ext.lstrip('.'))
                for ext in split_comma_separated(value)
            ]

        if file_patterns:
            if self.include_default_file_patterns and self.file_patterns:
                file_patterns += self.file_patterns

            self.file_patterns = [
                file_pattern
                for file_pattern in sorted(set(file_patterns))
                if file_pattern
            ]


class FullRepositoryToolMixin(_MixinBase):
    """Mixin for tools that need access to the entire repository.

    This will take care of checking out a copy of the repository and applying
    patches from the diff being reviewed.

    Version Added:
        3.0:
        This replaced the legacy :py:class:`reviewbot.tools.RepositoryTool`.
    """

    working_directory_required = True

    def execute(
        self,
        review: Review,
        repository: (BaseRepository | None) = None,
        base_commit_id: (str | None) = None,
        **kwargs,
    ) -> None:
        """Perform a review using the tool.

        Args:
            review (reviewbot.processing.review.Review):
                The review object.

            settings (dict, optional):
                Tool-specific settings.

            repository (reviewbot.repositories.Repository, optional):
                The repository.

            base_commit_id (str, optional):
                The ID of the commit that the patch should be applied to.
        """
        assert repository is not None

        repository.sync()
        working_dir = repository.checkout(base_commit_id)

        # Patch all the files first.
        with chdir(working_dir):
            for f in review.files:
                self.logger.debug('Patching %s', f.dest_file)
                f.apply_patch(working_dir)

            # Now run the tool for everything.
            super().execute(review, **kwargs)


class JavaToolMixin(_MixinBase):
    """Mixin for Java-based tools.

    Version Added:
        3.0
    """

    #: Main class to call to run the Java application.
    #:
    #: Type:
    #:     str
    java_main: ClassVar[str | None] = None

    #: The key identifying the classpaths to use.
    #:
    #: Type:
    #:     str
    java_classpaths_key: ClassVar[str | None] = None

    exe_dependencies = ['java']

    #: Whether there's a Java runtime installed.
    _has_java_runtime: ClassVar[bool]

    @classmethod
    def set_has_java_runtime(
        cls,
        has_runtime: bool,
    ) -> None:
        """Set whether there's a Java runtime installed.

        Args:
            has_runtime (bool):
                Whether there's a runtime installed.
        """
        JavaToolMixin._has_java_runtime = has_runtime

    @classmethod
    def clear_has_java_runtime(cls) -> None:
        """Clear whether there's a Java runtime installed.

        This will force the next dependency check to re-check for a runtime.
        """
        try:
            delattr(JavaToolMixin, '_has_java_runtime')
        except AttributeError:
            pass

    def check_dependencies(self, **kwargs) -> bool:
        """Verify the tool's dependencies are installed.

        This will invoke the base class's dependency checking, ensuring that
        :command:`java` is available, and will then attempt to run the
        configured Java class (:py:attr:`java_main`), checking that it could
        be found.

        Returns:
            bool:
            True if all dependencies for the tool are satisfied. If this
            returns False, the worker will not listen for this Tool's queue,
            and a warning will be logged.
        """
        # Run any standard dependency checks.
        if not super().check_dependencies(**kwargs):
            return False

        # Make sure that `java` has a suitable runtime. It's not enough
        # to just be present in the path.
        if not hasattr(JavaToolMixin, '_has_java_runtime'):
            try:
                execute([config['exe_paths']['java'], '-version'])

                JavaToolMixin.set_has_java_runtime(True)
            except Exception:
                JavaToolMixin.set_has_java_runtime(False)

        if not JavaToolMixin._has_java_runtime:
            return False

        # If there's a classpath set, make sure the modules we need are in it.
        if self.java_classpaths_key is not None:
            classpath = \
                config['java_classpaths'].get(self.java_classpaths_key, [])

            if not self._check_java_classpath(classpath):
                return False

        # If this tool is invoked directly through Java with a Main class,
        # check it now.
        if self.java_main:
            output = execute(self._build_java_command(),
                             ignore_errors=True)

            return 'Could not find or load main class' not in output

        return True

    def build_base_command(self, **kwargs) -> list[str]:
        """Build the base command line used to review files.

        Args:
            **kwargs (dict, unused):
                Additional keyword arguments.

        Returns:
            list of str:
            The base command line.
        """
        return self._build_java_command()

    def _build_java_command(self) -> list[str]:
        """Return the base Java command for running the class.

        This will build the class path and command line for running
        :py:attr:`java_main`.

        Returns:
            list of str:
            The base command line for running the Java class.
        """
        java_main = self.java_main
        assert java_main is not None

        classpath = ':'.join(
            config['java_classpaths'].get(self.java_classpaths_key, []))

        cmdline: list[str] = [config['exe_paths']['java']]

        if classpath:
            cmdline += ['-cp', classpath]

        cmdline.append(java_main)

        return cmdline

    def _check_java_classpath(
        self,
        classpath: Sequence[str],
    ) -> bool:
        """Return whether all entries in a classpath exist.

        Args:
            classpath (list of str):
                The classpath locations.

        Returns:
            bool:
            ``True`` if all entries exist on the filesystem. ``False`` if
            one or more are missing.
        """
        if not classpath:
            return False

        for path in classpath:
            if not path or not os.path.exists(path):
                return False

        return True
