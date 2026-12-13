import typer

hotplate_app = typer.Typer(rich_markup_mode="markdown")


@hotplate_app.callback(no_args_is_help=True)
def hotplate():
    """
    Commands for running a stirring hot plate and tracking it on a Simmate
    server (set by `client.host` and `client.api_key` in your settings).
    """


@hotplate_app.command()
def start(
    name: str = typer.Argument(
        ...,
        help="The unique name of the hot plate (e.g. 'Hotplate 1'). It is created on the server if it is new. Its wiring is read from `lab_automation.hotplates` in your settings, unless given with the options below.",
    ),
    stirrer_pins: tuple[int, int] = typer.Option(
        None,
        help="The GPIO pins for the stirrer motor, given as FORWARD BACKWARD. Defaults to this hot plate's `stirrer_pins` under `lab_automation.hotplates` in your settings.",
    ),
    heater_pin: int = typer.Option(
        None,
        help="The GPIO pin that switches the heater's solid state relay (SSR). Defaults to this hot plate's `heater_pin` under `lab_automation.hotplates` in your settings.",
    ),
    temp_sensor_id: str = typer.Option(
        None,
        help="The ID of the DS18B20 temperature probe. Defaults to this hot plate's `temp_sensor_id` under `lab_automation.hotplates` in your settings, or else the first probe found.",
    ),
    temperature: float = typer.Option(
        None,
        help="The starting target temperature (°C). If not given, the heater stays off.",
    ),
    stir_speed: float = typer.Option(
        0,
        help="The starting stirrer speed, from -1 (full backward) to 1 (full forward).",
    ),
    stir_on_time: float = typer.Option(
        None,
        help="Stir in cycles, running for this many seconds each cycle (e.g. 5). If not given, the stirrer runs continuously.",
    ),
    stir_off_time: float = typer.Option(
        0,
        help="Seconds to pause after each run of the stir cycle (e.g. 55). Needs --stir-on-time.",
    ),
    stir_alternate: bool = typer.Option(
        False,
        help="Reverse the stirrer's direction every cycle. Needs --stir-on-time.",
    ),
    total_time: float = typer.Option(
        None,
        help="Seconds to run before stopping. If not given, it runs until it is stopped.",
    ),
    offline: bool = typer.Option(
        False,
        help="Run without a Simmate server. Readings are only saved to CSV files on this computer.",
    ),
    sync_interval: float = typer.Option(
        5,
        help="Seconds between each reading. Each one is saved to a CSV file on this computer, then synced with the server (unless --offline).",
    ),
    remote_control: bool = typer.Option(
        True,
        help="Whether to apply target changes made on the server. With --no-remote-control, the targets can only be set here (the server can still stop the hot plate). Not used with --offline.",
    ),
):
    """
    Runs a stirring hot plate on this computer (e.g. a Raspberry Pi) until it
    is stopped (ctrl+c, `simmate-lab hotplate stop`, or --total-time).

    Readings are saved to CSV files on this computer (in
    `~/simmate/lab_automation/stirring_hot_plates/`) and sent to the server.
    Changes to the hot plate's targets on the server are applied at the next
    sync (unless --no-remote-control is given). With --offline, no server is
    used.

    To stir in bursts, give a stir cycle. For example, `--stir-speed 0.2
    --stir-on-time 5 --stir-off-time 55 --stir-alternate` stirs slowly for 5
    seconds every minute and reverses direction each time.

    The wiring can be saved in your settings so that only the name is needed:

    ```yaml
    lab_automation:
      hotplates:
        Hotplate 1:
          stirrer_pins: [23, 24]
          heater_pin: 16
    ```
    """
    from simmate.apps.lab_automation.devices import StirringHotPlate

    plate = StirringHotPlate(
        name=name,
        stirrer_pins=stirrer_pins,
        heater_pin=heater_pin,
        temp_sensor_id=temp_sensor_id,
    )
    plate.start(
        temperature=temperature,
        stir_speed=stir_speed,
        stir_on_time=stir_on_time,
        stir_off_time=stir_off_time,
        stir_alternate=stir_alternate,
        total_time=total_time,
        offline=offline,
        sync_interval=sync_interval,
        remote_control=remote_control,
    )


@hotplate_app.command()
def stop(
    name: str = typer.Argument(..., help="The name of the hot plate to stop."),
):
    """
    Asks a running hot plate to stop. Its heater and stirrer turn off at its
    next sync with the server. This can be run from any computer.
    """
    import requests

    from simmate.config import settings

    server_url = settings.client.host.rstrip("/")
    session = requests.Session()
    if settings.client.api_key:
        session.headers.update({"Authorization": f"Token {settings.client.api_key}"})

    response = session.post(
        f"{server_url}/apps/lab_automation/stirring_hot_plates/stop/",
        json=dict(name=name),
        timeout=10,
        # unauthenticated requests are redirected to the login page
        allow_redirects=False,
    )
    if response.is_redirect:
        raise PermissionError(
            f"Not logged in to {server_url}. Check that `client.api_key` "
            "is set in your simmate settings."
        )
    if not response.ok:
        raise RuntimeError(
            f"Failed to stop '{name}' ({response.status_code}): {response.text}"
        )
    print(f"Stop requested. '{name}' will shut down at its next sync.")
