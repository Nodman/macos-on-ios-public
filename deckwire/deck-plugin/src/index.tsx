import {
    ButtonItem,
    ConfirmModal,
    DialogButton,
    DropdownItem,
    Field,
    Focusable,
    Navigation,
    PanelSection,
    PanelSectionRow,
    SliderField,
    TextField,
    ToggleField,
    showModal,
    staticClasses,
} from "@decky/ui";
import {
    addEventListener,
    callable,
    definePlugin,
    removeEventListener,
    routerHook,
    toaster,
} from "@decky/api";
import { useEffect, useState } from "react";
import { FaGamepad } from "react-icons/fa";
import { ScreenBlanker, disposeBlanker } from "./blanker";
import { keepAwake } from "./keepawake";

type Host = { address: string; name: string; profile: string };
type ProfileInfo = { id: string; label: string; usb: boolean; qam: boolean };
// USB mode = the BIOS option "USB Dual Role Device". active: on right now.
// configured: what the next boot uses, or null if it can't be switched from here.
type UsbStatus = {
    bios: string;
    active: boolean;
    configured: boolean | null;
    error?: string;
};

// The cable's USB gadget and network (wired mode), from the daemon. See py_modules/sdcd/wired.py.
type WiredStatus = {
    gadget: {
        functions: string[];
        speed: string;
        identity: string;
        vendor_id: string;
        product_id: string;
    };
    udc: string | null;
    udc_state: string | null;
    speed: string | null;
    udc_max_speed: string | null;
    // set when the link is USB 2 or slower although USB 3 was asked for (a USB 2 only cable)
    speed_warning?: string | null;
    net: {
        ifname: string | null;
        up: boolean;
        deck_ip: string;
        mac_ip: string;
        leased: boolean;
        client_mac: string | null;
        firewall?: { firewalld: string | null; zone: string | null; opened: boolean; error: string | null };
        warning?: string | null;
    } | null;
    // every problem above in one list, for display
    warnings?: string[];
};

type PadMode = "touchpad" | "mouse";

type State = {
    running: boolean;
    state:
        | "off"
        | "starting"
        | "reconnecting"
        | "idle"
        | "pairing"
        | "waiting"
        | "connected";
    host: string;
    target: string | null;
    hosts: Host[];
    screen_off: boolean;
    options: {
        screen_off: boolean;
        pad_haptics: boolean;
        qam_to_host: boolean;
        keep_awake: boolean;
        switch_deck_layout: boolean;
        profile: string;
        connection: "bluetooth" | "usb";
        controller_grab: "connect" | "manual";
        controller_access: "grab" | "shared";
        usb_functions: string;
        usb_speed: string;
        usb_identity: "sony" | "neutral";
        usb_net: boolean;
        pad_mode: PadMode;
        toggle_chord: string;
        pointer_speed: number;
        pointer_accel: number;
        scroll_speed: number;
        scroll_invert: boolean;
        mouse_back_buttons: boolean;
    };
    profiles: ProfileInfo[];
    usb: UsbStatus | null;
    wired: WiredStatus | null;
    mouse_available: boolean;
    // wired: whether the daemon takes the Deck's controller when a computer is attached
    controller_wanted?: boolean;
    error: string | null;
};

const getState = callable<[], State>("get_state");
const setEnabled = callable<[enabled: boolean], State>("set_enabled");
const pair = callable<[], void>("pair");
const connect = callable<[address: string], void>("connect");
const forget = callable<[address: string], State>("forget");
const toggleScreen = callable<[], void>("toggle_screen");
const setOption = callable<
    [key: string, value: boolean | number | string],
    State
>("set_option");
const setUsbMode = callable<[enabled: boolean], State>("set_usb_mode");
const getVersion = callable<[], string>("get_version");
const typeText = callable<[text: string], void>("type_text");
const setController = callable<[on: boolean], void>("set_controller");

// deckwire has no releases of its own, so upstream's "Check for updates" (which asks
// jmedina21's GitHub releases) is left out.
function AboutSection() {
    const [version, setVersion] = useState("");
    useEffect(() => {
        getVersion().then(setVersion);
    }, []);
    return (
        <PanelSection title="About">
            <PanelSectionRow>
                <Field
                    label="Version"
                    description={`${version || "unknown"} — a fork of Deck as Controller 0.6.8 by jmedina21 (MIT)`}
                />
            </PanelSectionRow>
        </PanelSection>
    );
}

/** The type's name without its "(back buttons)" note, for use in sentences. */
function profileName(s: State, id: string): string {
    const label = s.profiles.find((p) => p.id === id)?.label ?? id;
    return label.split(" (")[0];
}

/** A short headline, plus at most one line on what to do next. */
function status(s: State): { title: string; hint?: string } {
    const target = s.hosts.find((h) => h.address === s.target);
    switch (s.state) {
        case "off":
            return { title: "Off" };
        case "starting":
            return { title: "Starting…" };
        case "pairing":
            if (s.options.profile === "switch_pro") {
                return {
                    title: "Ready to pair",
                    hint: "On a Switch, open Controllers → Change Grip/Order. On other devices, open Bluetooth settings and pick “Pro Controller”.",
                };
            }
            return {
                title: "Ready to pair",
                hint: `On your device, open Bluetooth settings and pick the Deck. It shows up as a ${profileName(s, s.options.profile)} controller.`,
            };
        case "reconnecting":
            return {
                title: `Connecting to ${target?.name ?? "your device"}…`,
                hint: "Make sure its Bluetooth is on.",
            };
        case "idle":
            return target
                ? { title: `Disconnected from ${target.name}` }
                : {
                      title: "No device paired yet",
                      hint: "Pair one below as this controller type.",
                  };
        case "waiting":
            if (s.wired?.udc_state === "configured") {
                return {
                    title: "Cable connected",
                    hint: s.controller_wanted
                        ? undefined
                        : "Steam has the Deck's controls. Turn on “Use as controller” to hand them to the computer.",
                };
            }
            return {
                title: "Waiting for the cable",
                hint: "Connect the Deck to your computer with a USB-C cable.",
            };
        case "connected":
            return { title: `Connected to ${s.host}` };
    }
}

/** Separate lines of description text, for steps and tips. */
function Lines({ lines }: { lines: string[] }) {
    return (
        <>
            {lines.map((line) => (
                <div key={line} style={{ marginTop: "4px" }}>
                    {line}
                </div>
            ))}
        </>
    );
}

function UsbModeRows({
    s,
    setState,
}: {
    s: State;
    setState: (s: State) => void;
}) {
    const u = s.usb;
    if (!u) {
        return (
            <PanelSectionRow>
                <Field description="Checking USB mode…" />
            </PanelSectionRow>
        );
    }
    const switchable = u.configured !== null;
    const confirmSwitch = (enable: boolean) =>
        showModal(
            <ConfirmModal
                strTitle={enable ? "Turn on USB mode?" : "Turn off USB mode?"}
                strDescription={
                    enable
                        ? "The Deck restarts to turn it on. While USB mode is on, USB drives, hubs and docks " +
                          "may not work, the Deck can't boot from USB, and it charges slowly from a computer. " +
                          "You can turn it off here at any time."
                        : "The Deck restarts and its USB-C port works normally again."
                }
                strOKButtonText={
                    enable ? "Turn on and restart" : "Turn off and restart"
                }
                onOK={async () => {
                    const next = await setUsbMode(enable);
                    setState(next);
                    if (next.usb?.configured === enable)
                        SteamClient.System.RestartPC();
                }}
            />,
        );

    if (switchable && u.configured !== u.active) {
        return (
            <>
                <PanelSectionRow>
                    <Field
                        description={`USB mode turns ${u.configured ? "on" : "off"} after a restart.`}
                    />
                </PanelSectionRow>
                <PanelSectionRow>
                    <ButtonItem
                        layout="below"
                        onClick={() => SteamClient.System.RestartPC()}
                    >
                        Restart now
                    </ButtonItem>
                </PanelSectionRow>
            </>
        );
    }
    if (u.active) {
        return (
            <>
                <PanelSectionRow>
                    <Field description="USB mode is on." />
                </PanelSectionRow>
                {switchable && (
                    <PanelSectionRow>
                        <ButtonItem
                            layout="below"
                            onClick={() => confirmSwitch(false)}
                        >
                            Turn off USB mode
                        </ButtonItem>
                    </PanelSectionRow>
                )}
            </>
        );
    }
    if (switchable) {
        return (
            <>
                <PanelSectionRow>
                    <Field description="A cable needs USB mode, which lets the USB-C port act as a controller. Turning it on restarts the Deck." />
                </PanelSectionRow>
                <PanelSectionRow>
                    <ButtonItem
                        layout="below"
                        onClick={() => confirmSwitch(true)}
                    >
                        Turn on USB mode
                    </ButtonItem>
                </PanelSectionRow>
            </>
        );
    }
    return (
        <PanelSectionRow>
            <Field
                label="Turn on USB mode in the BIOS"
                description={
                    <>
                        {`It can't be switched from here on BIOS ${u.bios || "(unknown)"}.`}
                        <Lines
                            lines={[
                                "1. Turn the Deck off.",
                                "2. Hold Volume + and press Power.",
                                "3. Setup Utility → Advanced → USB Configuration.",
                                "4. Set USB Dual Role Device to DRD.",
                            ]}
                        />
                    </>
                }
            />
        </PanelSectionRow>
    );
}

// ---- deckwire: the cable (USB gadget and network) and the trackpads ----

const FUNCTION_SETS = [
    { data: "ncm,dualsense,mousekbd", label: "Network + controller + mouse/keyboard" },
    { data: "ncm,dualsense", label: "Network + controller" },
    { data: "dualsense,mousekbd", label: "Controller + mouse/keyboard" },
    { data: "dualsense", label: "Controller only (as Deck as Controller)" },
    { data: "ncm", label: "Network only" },
];
const SPEEDS = [
    { data: "super-speed-plus", label: "USB 3 SuperSpeed+ (10 Gbit/s)" },
    { data: "super-speed", label: "USB 3 SuperSpeed (5 Gbit/s)" },
    { data: "high-speed", label: "USB 2 (480 Mbit/s, as Deck as Controller)" },
];
const IDENTITIES = [
    { data: "sony", label: "Sony DualSense" },
    { data: "neutral", label: "Neutral (Linux composite device)" },
];
const SPEED_NAMES: Record<string, string> = {
    "full-speed": "USB 1 (12 Mbit/s)",
    "high-speed": "USB 2 (480 Mbit/s)",
    "super-speed": "USB 3 SuperSpeed (5 Gbit/s)",
    "super-speed-plus": "USB 3 SuperSpeed+ (10 Gbit/s)",
};
const CHORDS = [
    { data: "r1", label: "⋯ + R1" },
    { data: "l1", label: "⋯ + L1" },
    { data: "r3", label: "⋯ + R3" },
    { data: "l3", label: "⋯ + L3" },
    { data: "view", label: "⋯ + View" },
    { data: "menu", label: "⋯ + Menu" },
    { data: "off", label: "Off" },
];

function chordLabel(s: State): string | null {
    return CHORDS.find((c) => c.data === s.options.toggle_chord && c.data !== "off")?.label ?? null;
}

function CableStatusRows({ s }: { s: State }) {
    const w = s.wired;
    if (!s.running || !w) return null;
    const attached = w.udc_state === "configured";
    const link = attached
        ? (SPEED_NAMES[w.speed ?? ""] ?? w.speed ?? "unknown speed")
        : `Not connected (${w.udc_state ?? "unknown"})`;
    const net = w.net;
    return (
        <>
            <PanelSectionRow>
                <Field label="USB link" description={link} />
            </PanelSectionRow>
            {(w.warnings ?? []).map((text) => (
                <PanelSectionRow key={text}>
                    <Field label="⚠ Check" description={text} />
                </PanelSectionRow>
            ))}
            {net && (
                <>
                    <PanelSectionRow>
                        <Field
                            label="Network"
                            description={net.up ? `Up (${net.ifname})` : "Down"}
                        />
                    </PanelSectionRow>
                    <PanelSectionRow>
                        <Field
                            label="Addresses"
                            description={`Deck ${net.deck_ip}, computer ${net.mac_ip}${net.leased ? "" : " (not handed out yet)"}`}
                        />
                    </PanelSectionRow>
                </>
            )}
        </>
    );
}

function CableOptionRows({
    s,
    busy,
    setState,
}: {
    s: State;
    busy: boolean;
    setState: (s: State) => void;
}) {
    // Rebuilding the USB device would drop the cable's network, so these wait for the next start.
    const later = s.running
        ? "Takes effect the next time you turn on “Cable to the computer”."
        : undefined;
    const sets = FUNCTION_SETS.some((f) => f.data === s.options.usb_functions)
        ? FUNCTION_SETS
        : [...FUNCTION_SETS, { data: s.options.usb_functions, label: s.options.usb_functions }];
    const set = (key: string) => async (o: { data: unknown }) =>
        setState(await setOption(key, o.data as string));
    return (
        <>
            <PanelSectionRow>
                <DropdownItem
                    label="Over the cable"
                    layout="below"
                    description={later}
                    disabled={busy}
                    rgOptions={sets}
                    selectedOption={s.options.usb_functions}
                    onChange={set("usb_functions")}
                />
            </PanelSectionRow>
            <PanelSectionRow>
                <DropdownItem
                    label="Take the controller"
                    layout="below"
                    description={
                        later ??
                        "Manual: the cable carries the network (and mouse and keyboard) until you turn on “Use as controller”; Steam keeps the Deck's controls meanwhile."
                    }
                    disabled={busy}
                    rgOptions={[
                        { data: "connect", label: "When the computer connects" },
                        { data: "manual", label: "Manually" },
                    ]}
                    selectedOption={s.options.controller_grab}
                    onChange={set("controller_grab")}
                />
            </PanelSectionRow>
            <PanelSectionRow>
                <DropdownItem
                    label="Controller sharing"
                    layout="below"
                    description={
                        later ??
                        "Share with Steam: sticks and buttons go to the computer; the trackpads, STEAM and ⋯ stay with SteamOS (for the stream's mouse). In the Punktfunk client, turn off “Forward controllers”."
                    }
                    disabled={busy}
                    rgOptions={[
                        { data: "grab", label: "Take all of it" },
                        { data: "shared", label: "Share with Steam" },
                    ]}
                    selectedOption={s.options.controller_access}
                    onChange={set("controller_access")}
                />
            </PanelSectionRow>
            <PanelSectionRow>
                <DropdownItem
                    label="USB speed"
                    layout="below"
                    description={
                        later ??
                        "The fastest the Deck asks for. The Deck reaches 5 and 10 Gbit/s with a USB 3 cable; the link above shows what it got."
                    }
                    disabled={busy}
                    rgOptions={SPEEDS}
                    selectedOption={s.options.usb_speed}
                    onChange={set("usb_speed")}
                />
            </PanelSectionRow>
            <PanelSectionRow>
                <DropdownItem
                    label="Shows up as"
                    layout="below"
                    description={
                        later ??
                        "Neutral is for testing: games and Steam may not see a DualSense then."
                    }
                    disabled={busy}
                    rgOptions={IDENTITIES}
                    selectedOption={s.options.usb_identity}
                    onChange={set("usb_identity")}
                />
            </PanelSectionRow>
            {s.options.usb_functions.split(",").includes("ncm") && (
                <PanelSectionRow>
                    <ToggleField
                        label="Give the computer an address"
                        description={
                            later ??
                            "Sets up the cable's network and hands the computer its address (DHCP)."
                        }
                        checked={s.options.usb_net}
                        onChange={async (v) => setState(await setOption("usb_net", v))}
                    />
                </PanelSectionRow>
            )}
        </>
    );
}

function TrackpadRows({ s, setState }: { s: State; setState: (s: State) => void }) {
    const hasMouse = s.options.usb_functions.split(",").includes("mousekbd");
    const mouse = hasMouse && s.options.pad_mode === "mouse";
    const set = (key: string) => async (v: boolean | number | string) =>
        setState(await setOption(key, v));
    const chord = chordLabel(s);
    return (
        <>
            <PanelSectionRow>
                <DropdownItem
                    label="Trackpads"
                    layout="below"
                    description={
                        !hasMouse
                            ? "A mouse needs the mouse/keyboard function (Over the cable)."
                            : mouse
                              ? "Right pad moves, left pad scrolls. Right click = left button, left click = right button."
                              : "The trackpads are the DualSense touchpad."
                    }
                    disabled={!hasMouse}
                    rgOptions={[
                        { data: "touchpad", label: "DualSense touchpad" },
                        { data: "mouse", label: "Mouse" },
                    ]}
                    selectedOption={hasMouse ? s.options.pad_mode : "touchpad"}
                    onChange={(o) => set("pad_mode")(o.data as string)}
                />
            </PanelSectionRow>
            {hasMouse && (
                <PanelSectionRow>
                    <DropdownItem
                        label="Switch with"
                        description={chord ? "Hold ⋯ and press the button. Holding ⋯ for 2 seconds still stops." : undefined}
                        rgOptions={CHORDS}
                        selectedOption={s.options.toggle_chord}
                        onChange={(o) => set("toggle_chord")(o.data as string)}
                    />
                </PanelSectionRow>
            )}
            {mouse && (
                <>
                    <PanelSectionRow>
                        <SliderField
                            label="Pointer speed"
                            value={s.options.pointer_speed}
                            min={0.25}
                            max={4}
                            step={0.05}
                            showValue
                            resetValue={1}
                            onChange={set("pointer_speed")}
                        />
                    </PanelSectionRow>
                    <PanelSectionRow>
                        <SliderField
                            label="Pointer acceleration"
                            value={s.options.pointer_accel}
                            min={0}
                            max={3}
                            step={0.1}
                            showValue
                            resetValue={0.5}
                            onChange={set("pointer_accel")}
                        />
                    </PanelSectionRow>
                    <PanelSectionRow>
                        <SliderField
                            label="Scroll speed"
                            value={s.options.scroll_speed}
                            min={0.25}
                            max={4}
                            step={0.05}
                            showValue
                            resetValue={1}
                            onChange={set("scroll_speed")}
                        />
                    </PanelSectionRow>
                    <PanelSectionRow>
                        <ToggleField
                            label="Reverse scrolling"
                            description="On top of the computer's own scroll direction setting."
                            checked={s.options.scroll_invert}
                            onChange={set("scroll_invert")}
                        />
                    </PanelSectionRow>
                    <PanelSectionRow>
                        <ToggleField
                            label="Back buttons as mouse buttons"
                            description="L4 = back, R4 = forward, L5 / R5 = middle click. Off: the paddles stay controller buttons."
                            checked={s.options.mouse_back_buttons}
                            onChange={set("mouse_back_buttons")}
                        />
                    </PanelSectionRow>
                </>
            )}
        </>
    );
}

function KeyboardRows({ s }: { s: State }) {
    const [text, setText] = useState("");
    if (s.state !== "connected" || !s.mouse_available) return null;
    return (
        <>
            <PanelSectionRow>
                <TextField
                    label="Type on the computer"
                    description="US keyboard layout."
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                />
            </PanelSectionRow>
            <PanelSectionRow>
                <ButtonItem
                    layout="below"
                    disabled={!text}
                    onClick={async () => {
                        await typeText(text);
                        setText("");
                    }}
                >
                    Send text
                </ButtonItem>
            </PanelSectionRow>
        </>
    );
}

function useBackendState(): [State | null, (s: State) => void] {
    const [state, setState] = useState<State | null>(null);
    useEffect(() => {
        getState().then(setState);
        const listener = addEventListener<[State]>("state", setState);
        return () => {
            removeEventListener("state", listener);
        };
    }, []);
    return [state, setState];
}

function HostRow({ s, host }: { s: State; host: Host }) {
    const sameType = host.profile === s.options.profile;
    const connected = s.state === "connected" && s.target === host.address;
    const description = connected
        ? "Connected"
        : sameType
          ? `Paired as ${profileName(s, host.profile)}`
          : `Paired as ${profileName(s, host.profile)}. Switch to that type to use it.`;
    return (
        <PanelSectionRow>
            <Field
                label={host.name}
                description={description}
                childrenLayout="below"
            >
                <Focusable
                    flow-children="horizontal"
                    style={{ display: "flex", gap: "8px", width: "100%" }}
                >
                    <DialogButton
                        style={{ flex: 1, minWidth: 0 }}
                        disabled={!s.running || !sameType || connected}
                        onClick={() => connect(host.address)}
                    >
                        Connect
                    </DialogButton>
                    <DialogButton
                        style={{ flex: 1, minWidth: 0 }}
                        onClick={() => forget(host.address)}
                    >
                        Forget
                    </DialogButton>
                </Focusable>
            </Field>
        </PanelSectionRow>
    );
}

function Content() {
    const [s, setState] = useBackendState();
    const [busy, setBusy] = useState(false);
    if (!s) return null;

    const withBusy = (fn: () => Promise<State>) => async () => {
        setBusy(true);
        try {
            setState(await fn());
        } finally {
            setBusy(false);
        }
    };
    const wired = s.options.connection === "usb";
    // Only types with a ⋯ button of their own can take the Deck's.
    const hasQam = !!s.profiles.find((p) => p.id === s.options.profile)?.qam;
    const sendsQam = hasQam && s.options.qam_to_host;
    const profiles = wired ? s.profiles.filter((p) => p.usb) : s.profiles;
    const needsUsbMode = wired && !s.running && !s.usb?.active;
    const st = status(s);

    return (
        <>
            <PanelSection>
                <PanelSectionRow>
                    <ToggleField
                        label={wired ? "Cable to the computer" : "Use as controller"}
                        description={
                            needsUsbMode
                                ? "Turn on USB mode below first."
                                : undefined
                        }
                        checked={s.running}
                        disabled={busy || needsUsbMode}
                        onChange={(enabled) =>
                            withBusy(() => setEnabled(enabled))()
                        }
                    />
                </PanelSectionRow>
                {s.running && (
                    <PanelSectionRow>
                        <Field label={st.title} description={st.hint} />
                    </PanelSectionRow>
                )}
                {s.running && wired && (
                    <PanelSectionRow>
                        <ToggleField
                            label="Use as controller"
                            description="Off: Steam keeps the Deck's controls and the cable stays up. While on, holding ⋯ for 2 seconds gives them back to Steam."
                            checked={!!s.controller_wanted}
                            disabled={busy}
                            onChange={(on) => setController(on)}
                        />
                    </PanelSectionRow>
                )}
                {s.error && (
                    <PanelSectionRow>
                        <Field label="Last error" description={s.error} />
                    </PanelSectionRow>
                )}
                {s.state === "connected" && (
                    <PanelSectionRow>
                        <ButtonItem
                            layout="below"
                            onClick={() => toggleScreen()}
                        >
                            {s.screen_off
                                ? "Turn Deck screen on"
                                : "Turn Deck screen off"}
                        </ButtonItem>
                    </PanelSectionRow>
                )}
            </PanelSection>

            <PanelSection title="Connection">
                <PanelSectionRow>
                    <DropdownItem
                        label="Connect with"
                        disabled={busy}
                        rgOptions={[
                            { data: "bluetooth", label: "Bluetooth" },
                            { data: "usb", label: "USB cable" },
                        ]}
                        selectedOption={s.options.connection}
                        onChange={(o) =>
                            withBusy(() =>
                                setOption("connection", o.data as string),
                            )()
                        }
                    />
                </PanelSectionRow>
                {wired && <UsbModeRows s={s} setState={setState} />}
            </PanelSection>

            {wired && (
                <PanelSection title="Cable">
                    <CableStatusRows s={s} />
                    <CableOptionRows s={s} busy={busy} setState={setState} />
                </PanelSection>
            )}

            {wired && (
                <PanelSection title="Trackpads">
                    <TrackpadRows s={s} setState={setState} />
                    <KeyboardRows s={s} />
                </PanelSection>
            )}

            <PanelSection title="Controller type">
                <PanelSectionRow>
                    <DropdownItem
                        layout="below"
                        description={
                            wired
                                ? "Only the PS5 types work over USB."
                                : "Each type is paired separately."
                        }
                        disabled={busy}
                        rgOptions={profiles.map((p) => ({
                            data: p.id,
                            label: p.label,
                        }))}
                        selectedOption={s.options.profile}
                        onChange={(o) =>
                            withBusy(() =>
                                setOption("profile", o.data as string),
                            )()
                        }
                    />
                </PanelSectionRow>
            </PanelSection>

            <PanelSection title="While connected">
                <PanelSectionRow>
                    <Field
                        description={
                            <Lines
                                lines={[
                                    sendsQam
                                        ? "Press Steam + ⋯ or tap the screen to turn the screen on or off."
                                        : "Press ⋯ or tap the screen to turn the screen on or off.",
                                    "Hold ⋯ for 2 seconds to stop.",
                                    ...(wired && chordLabel(s) &&
                                    s.options.usb_functions.split(",").includes("mousekbd")
                                        ? [`Press ${chordLabel(s)} to switch the trackpads between touchpad and mouse.`]
                                        : []),
                                    ...(wired
                                        ? []
                                        : [
                                              "Bluetooth controllers and keyboards paired to the Deck are paused.",
                                          ]),
                                ]}
                            />
                        }
                    />
                </PanelSectionRow>

                {!wired && (
                    <PanelSection title="Devices">
                        {s.hosts.map((h) => (
                            <HostRow key={h.address} s={s} host={h} />
                        ))}
                        {s.running &&
                            s.state !== "connected" &&
                            s.state !== "pairing" && (
                                <PanelSectionRow>
                                    <ButtonItem
                                        layout="below"
                                        onClick={() => pair()}
                                    >
                                        Pair a new device
                                    </ButtonItem>
                                </PanelSectionRow>
                            )}
                        {!s.running && s.hosts.length === 0 && (
                            <PanelSectionRow>
                                <Field description="Turn on “Use as controller” to pair a device." />
                            </PanelSectionRow>
                        )}
                    </PanelSection>
                )}

                <PanelSection title="Options">
                    <PanelSectionRow>
                        <ToggleField
                            label="Screen off while connected"
                            checked={s.options.screen_off}
                            onChange={async (v) =>
                                setState(await setOption("screen_off", v))
                            }
                        />
                    </PanelSectionRow>
                    <PanelSectionRow>
                        <ToggleField
                            label="Keep the Deck awake while connected"
                            description="Turns off the Deck's sleep timer while connected, it doesn't see you using it otherwise."
                            checked={s.options.keep_awake}
                            onChange={async (v) =>
                                setState(await setOption("keep_awake", v))
                            }
                        />
                    </PanelSectionRow>
                    {s.options.profile === "switch_pro" && (
                        <PanelSectionRow>
                            <ToggleField
                                label="Keep the Deck's A/B/X/Y"
                                description="Each button sends its own letter instead of the one in the same spot on a Switch."
                                checked={s.options.switch_deck_layout}
                                onChange={async (v) =>
                                    setState(await setOption("switch_deck_layout", v))
                                }
                            />
                        </PanelSectionRow>
                    )}
                    {hasQam && (
                        <PanelSectionRow>
                            <ToggleField
                                label="Send ⋯ to your device"
                                description="Steam + ⋯ then turns the Deck screen on or off."
                                checked={s.options.qam_to_host}
                                onChange={async (v) =>
                                    setState(await setOption("qam_to_host", v))
                                }
                            />
                        </PanelSectionRow>
                    )}
                </PanelSection>
            </PanelSection>

            <AboutSection />
        </>
    );
}

export default definePlugin(() => {
    let lastState: State["state"] = "off";
    // Also puts the sleep timers back if Steam or the plugin went down while connected.
    getState().then((s) => keepAwake(s.state === "connected" && s.options.keep_awake));
    const stateListener = addEventListener<[State]>("state", (s) => {
        keepAwake(s.state === "connected" && s.options.keep_awake);
        if (s.state === "connected" && lastState !== "connected") {
            // The Deck's controller now belongs to the host, so the menu can't be used anyway.
            Navigation.CloseSideMenus();
            toaster.toast({
                title: "deckwire",
                body: `Connected to ${s.host}`,
            });
        } else if (lastState === "connected" && s.state !== "connected") {
            toaster.toast({
                title: "deckwire",
                body: "Disconnected",
            });
        }
        lastState = s.state;
    });
    routerHook.addGlobalComponent("DeckwireBlanker", ScreenBlanker);
    const errorListener = addEventListener<[string]>("error", (message) => {
        toaster.toast({ title: "deckwire", body: message });
    });
    const releasedListener = addEventListener<[]>("released_from_deck", () => {
        toaster.toast({
            title: "deckwire",
            body: "Controls given back to Steam. The cable stays connected.",
        });
    });

    return {
        name: "deckwire",
        titleView: <div className={staticClasses.Title}>deckwire</div>,
        content: <Content />,
        icon: <FaGamepad />,
        onDismount() {
            keepAwake(false);
            routerHook.removeGlobalComponent("DeckwireBlanker");
            disposeBlanker();
            removeEventListener("state", stateListener);
            removeEventListener("error", errorListener);
            removeEventListener("released_from_deck", releasedListener);
        },
    };
});
