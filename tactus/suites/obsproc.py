"""Ecflow obs processing suite."""

from pathlib import Path

from tactus.datetime_utils import as_timedelta
from tactus.os_utils import tactusmakedirs
from tactus.suites.base import (
    EcflowSuiteFamily,
    EcflowSuiteTask,
    SuiteDefinition,
)
from tactus.suites.obs_components import ObservationFamily
from tactus.suites.suite_utils import Cycles, daily_repeat


class ObsprocSuiteDefinition(SuiteDefinition):
    """Obsprocessing."""

    def __init__(
        self,
        config,
        dry_run=False,
    ):
        """Construct the definition.

        One family per cycle, from general.times.start to general.times.end.
        With suite_control.do_repeat, only the cycles of one day are defined,
        in a family that is repeated over the dates (ecflow variable YMD).

        Args:
            config (ParsedConfig): Configuration file
            dry_run (bool, optional): Dry run not using ecflow. Defaults to False.

        Raises:
            ModuleNotFoundError: If ecflow is not loaded and not dry_run

        """
        # Call the base class constructor
        SuiteDefinition.__init__(self, config, dry_run=dry_run)

        unix_group = self.platform.get_platform_value("unix_group")
        tactusmakedirs(self.joboutdir, unixgroup=unix_group)

        # Get the default input template path
        input_template = (
            Path(__file__).parent.resolve() / "../templates/ecflow/default.py"
        )
        input_template = input_template.as_posix()

        prep_run = EcflowSuiteTask(
            "PrepRun",
            self.suite,
            config,
            self.task_settings,
            self.ecf_files,
            input_template=input_template,
            ecf_files_remotely=self.ecf_files_remotely,
        )

        cycle_length = config["general.times.cycle_length"]
        cycles = list(
            Cycles(
                first_cycle=config["general.times.start"],
                last_cycle=config["general.times.end"],
                cycle_length=cycle_length,
            )
        )
        repeat = None
        if config.get("suite_control.do_repeat", False):
            repeat, cycles = daily_repeat(cycles, as_timedelta(cycle_length))

        cycles_family = EcflowSuiteFamily(
            "Cycles",
            self.suite,
            self.ecf_files,
            trigger=prep_run,
            repeat=repeat,
            ecf_files_remotely=self.ecf_files_remotely,
        )

        # OBSTABLE sqlite files are independent of the DA activation and are
        # only supported for the surface stream.
        do_obstable = config.get("suite_control.do_obstable", False)
        previous = None
        for cycle in cycles:
            # The date is in YMD when repeating, so only the time names the family
            name = cycle.time if repeat is not None else f"{cycle.day}_{cycle.time}"
            cycle_family = EcflowSuiteFamily(
                name,
                cycles_family,
                self.ecf_files,
                variables={"BASETIME": cycle.basetime, "VALIDTIME": cycle.validtime},
                trigger=previous,
                ecf_files_remotely=self.ecf_files_remotely,
            )
            for da_stream in ("surface", "upper_air"):
                do_odb = config.get(f"da.{da_stream}.active", False)
                do_sqlite = do_obstable and da_stream == "surface"
                if do_odb or do_sqlite:
                    ObservationFamily(
                        cycle_family,
                        config,
                        self.task_settings,
                        input_template,
                        self.ecf_files,
                        da_stream=da_stream,
                        obs_types=config.get("observations.obs_types"),
                        ecf_files_remotely=self.ecf_files_remotely,
                        odb=do_odb,
                        obstable=do_sqlite,
                    )
            previous = cycle_family

        if config["suite_control.do_cleaning"]:
            EcflowSuiteTask(
                "PostMortem",
                self.suite,
                config,
                self.task_settings,
                self.ecf_files,
                input_template=input_template,
                trigger=cycles_family,
                variables={
                    "TACTUS_TASK": "Cleaning",
                    "ARGS": "cleaning_type=PostMortem",
                },
                ecf_files_remotely=self.ecf_files_remotely,
            )
