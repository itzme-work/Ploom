import { stopCommand } from "./stop-command";
import { useConfirmation } from "./subscriptions/confirm";
import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
	House,
	Layers,
	Server,
	Settings,
	ChartLine,
	Cloud,
	Plus,
} from "lucide-react";
import { Channel, invoke, isTauri } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import semver from "semver";
import { choices, useSettings } from "./store";
import { checkRelease, current, type Release } from "./releases";
import "./style.css";
import { Subscriptions, Servers, download } from "./subscriptions/Screens";
import { usage } from "./subscriptions/library";
import { getCurrent, onOpenUrl } from "@tauri-apps/plugin-deep-link";
import { startLibrary, useLibrary } from "./subscriptions/manager";
function App() {
	const [searchSettings, setSearchSettings] = useState("");
	const [history, setHistory] = useState<Release[]>([]);
	const [subFilter, setSubFilter] = useState("");
	const menu = useRef<HTMLDialogElement>(null);
	function openImport(key: string) {
		menu.current?.close();
		nav(1);
		requestAnimationFrame(() => {
			const element = document.getElementById(
				"import-" + (key === "image" ? "file" : key),
			);
			if (!element) return;
			element.scrollIntoView({ block: "center" });
			if (element instanceof HTMLInputElement && element.type === "file")
				element.accept =
					key === "image" ? "image/png,image/jpeg,image/webp" : "";
			if (key === "url" || key === "manual") element.focus();
			else element.click();
		});
	}
	const library = useLibrary((s) => s.data);
	const selectedSub = library.subscriptions.find(
		(s) => s.enabled && s.entries.some((e) => e.id === library.selected),
	);
	const selectedServer = selectedSub?.entries.find(
		(e) => e.id === library.selected,
	);
	useEffect(startLibrary, []);

	const { prefs: p, set } = useSettings(),
		[page, nav] = useState(0),
		[message, msg] = useState(""),
		[result, show] = useState(""),
		[busy, loading] = useState(false);
	const ru =
			p.language === "Русский" ||
			(p.language === "System" && navigator.language.startsWith("ru")),
		t = (a: string, b: string) => (ru ? a : b);
	const { ask: confirmLan, prompt: lanPrompt } = useConfirmation(ru);
	const [downloading, setDownloading] = useState(false);
	const android = isTauri() && /Android/.test(navigator.userAgent);
	const [tunnel, setTunnel] = useState("idle");
	const systemProxy = p.windowsMode === "System Proxy";
	const tunMode = p.windowsMode === "VPN / TUN";
	const [elapsed, setElapsed] = useState<number>();
	const [retry, setRetry] = useState(0);
	const [online, setOnline] = useState(navigator.onLine);
	const intended = useRef("");
	const [generation, refreshState] = useState(0);
	useEffect(() => {
		const update = () => setOnline(navigator.onLine);
		window.addEventListener("online", update);
		window.addEventListener("offline", update);
		return () => {
			window.removeEventListener("online", update);
			window.removeEventListener("offline", update);
		};
	}, []);
	const [totals, setTotals] = useState<number[]>();
	const [traffic, setTraffic] = useState<number[]>();
	const [proxyPort, setProxyPort] = useState<number>();
	const windows = isTauri() && /Windows/.test(navigator.userAgent);
	const [probeBusy, setProbeBusy] = useState(false);
	const [probeMs, setProbeMs] = useState<number>();
	const probeEpoch = useRef(0);
	useEffect(() => {
		probeEpoch.current++;
		setProbeMs(undefined);
	}, [tunnel, proxyPort, online, selectedServer?.id]);
	const [notificationMissing, setNotificationMissing] = useState(false);
	const [requesting, request] = useState(false);
	const stopAction = stopCommand(tunnel);
	const stopping = !!stopAction;
	const connectionBusy = useRef(false);
	useEffect(() => {
		if (!android && !windows) return;
		let alive = true;
		let pending = false;
		const poll = async () => {
			if (pending || document.hidden) return;
			pending = true;
			await invoke<{
				state: string;
				port?: number;
				elapsed?: number;
				traffic?: number[];
				notificationPermissionMissing?: boolean;
			}>(android ? "tunnel_state" : "proxy_state")
				.then(
					({
						state,
						port,
						elapsed,
						traffic,
						notificationPermissionMissing,
					}) => {
						if (alive) {
							if (state === "idle" && stopping && online) intended.current = "";
							setTunnel(state);
							setElapsed(elapsed);
							setProxyPort(port);
							setTraffic(traffic);
							setNotificationMissing(notificationPermissionMissing === true);
						}
					},
				)
				.catch(() => {
					if (alive) setTunnel("unavailable");
				});
			pending = false;
		};
		void poll();
		document.addEventListener("visibilitychange", poll);
		const id =
			stopping ||
			requesting ||
			(generation > 0 && intended.current && retry < 3 && p.reconnect === "On")
				? setInterval(poll, 1500)
				: undefined;
		return () => {
			alive = false;
			clearInterval(id);
			document.removeEventListener("visibilitychange", poll);
		};
	}, [
		android,
		windows,
		generation,
		stopping,
		requesting,
		retry,
		online,
		p.reconnect,
	]);
	const retryAction = useRef(() => {});
	retryAction.current = () => void toggleTunnel(true);
	useEffect(() => {
		if (
			p.reconnect !== "On" ||
			!online ||
			requesting ||
			stopping ||
			retry >= 3 ||
			!intended.current ||
			intended.current !== selectedServer?.id ||
			!["idle", "error"].includes(tunnel) ||
			(windows && tunMode)
		)
			return;
		const timer = setTimeout(
			() => {
				setRetry((n) => n + 1);
				retryAction.current();
			},
			2000 * 2 ** retry,
		);
		return () => clearTimeout(timer);
	}, [
		p.reconnect,
		online,
		requesting,
		stopping,
		retry,
		selectedServer?.id,
		tunnel,
		windows,
		tunMode,
		generation,
	]);
	const connectFromTray = useRef(() => {});
	useEffect(() => {
		connectFromTray.current = () => {
			if (
				!requesting &&
				selectedServer &&
				(tunnel === "idle" || tunnel === "error")
			)
				void toggleTunnel();
		};
	});
	useEffect(() => {
		if (!windows) return;
		void invoke("tray_preferences", {
			minimize: p.minimizeToTray === "On",
			background: p.backgroundSubscriptions === "On",
			russian: ru,
		}).catch(() => {
			if (p.minimizeToTray === "On" || p.backgroundSubscriptions === "On")
				msg(t("Системный трей недоступен.", "System tray unavailable."));
		});
	}, [windows, ru, p.minimizeToTray, p.backgroundSubscriptions]);
	useEffect(() => {
		if (!windows) return;
		const listener = listen("ploom-connect-selected", () =>
			connectFromTray.current(),
		);
		return () => {
			void listener.then((stop) => stop());
		};
	}, [windows]);

	async function toggleTunnel(automatic = false) {
		if (!android && !windows) {
			msg(
				t(
					"Подключение доступно в приложении Android или Windows.",
					"Connections require the Android or Windows app.",
				),
			);
			return;
		}
		if (tunnel === "unavailable") {
			msg(t("Сетевое ядро недоступно.", "Network engine unavailable."));
			return;
		}
		if (!selectedServer && !stopping) {
			msg(
				t(
					"Добавьте подписку и выберите сервер.",
					"Add a subscription and select a server.",
				),
			);
			return;
		}
		if (!automatic) setRetry(0);
		if (
			!stopping &&
			windows &&
			tunMode &&
			!(await confirmLan(
				t(
					"Включить VPN для всей системы? Ploom загрузит Wintun 0.14.1 с wintun.net при первом запуске и запросит права администратора только для службы TUN. См. условия Wintun в папке engine.",
					"Route system traffic through VPN? Ploom downloads Wintun 0.14.1 from wintun.net on first use and requests elevation only for the TUN helper. See Wintun terms in engine.",
				),
			))
		)
			return;
		if (connectionBusy.current) return;
		connectionBusy.current = true;
		intended.current = stopping ? "" : (selectedServer?.id ?? "");
		request(true);
		try {
			if (stopAction) await invoke(stopAction);
			else {
				const command = android ? "tunnel_start" : "proxy_start";
				const raw = selectedServer?.raw;
				try {
					await invoke(command, {
						raw,
						system: systemProxy,
						tun: windows && tunMode,
					});
				} catch (error) {
					const required = String(error);
					if (!required.startsWith("lan:")) throw error;
					intended.current = "";
					const endpoint = required.slice(4);
					if (
						await confirmLan(
							t(
								"Разрешить это подключение к локальному серверу ",
								"Allow this connection to the local server ",
							) +
								endpoint +
								"?",
						)
					)
						await invoke(command, {
							raw,
							system: systemProxy,
							tun: windows && tunMode,
							lanEndpoint: endpoint,
						});
				}
			}
			msg("");
		} catch (reason) {
			if (stopAction)
				return msg(
					t(
						"Отключение не завершено. Повторите попытку.",
						"Disconnect incomplete. Please retry.",
					),
				);
			const code = String(reason);
			if (code !== "dns" && code !== "network") intended.current = "";
			if (code === "conflict")
				return msg(
					t(
						"Интерфейс PloomVPN уже используется.",
						"PloomVPN interface already in use.",
					),
				);
			if (code === "elevation")
				return msg(t("Запуск TUN не разрешён.", "TUN elevation declined."));
			if (code === "dns")
				return msg(
					t(
						"Не удалось определить адрес сервера.",
						"Server DNS lookup failed.",
					),
				);
			if (["integrity", "helper"].includes(code))
				return msg(
					t(
						"Проверьте целостность установки Ploom.",
						"Check the Ploom installation integrity.",
					),
				);
			msg(
				code === "protocol" || code === "options"
					? t(
							"Протокол или параметры пока не поддерживаются.",
							"Protocol or options are not supported yet.",
						)
					: t(
							"Не удалось запустить VPN. Проверьте адрес и системное разрешение.",
							"VPN startup failed. Check the endpoint and system permission.",
						),
			);
		} finally {
			connectionBusy.current = false;
			request(false);
			refreshState((n) => n + 1);
		}
	}
	const [available, offer] = useState("");
	const pages = [
		t("Главная", "Home"),
		t("Подписки", "Subscriptions"),
		t("Серверы", "Servers"),
		t("Настройки", "Settings"),
		t("Статистика", "Statistics"),
	];
	async function check() {
		if (busy) return;
		loading(true);
		show(t("Проверка обновлений…", "Checking for updates…"));
		offer("");
		try {
			const r = await checkRelease(p.channel === "Beta", setHistory);
			if (r && semver.gt(r.version, current)) offer(r.version);
			localStorage.setItem("ploom.lastCheck", new Date().toISOString());
			show(
				!r
					? t("Релизов пока нет", "No published releases")
					: semver.gt(r.version, current)
						? r.version + " · " + r.notes
						: semver.lt(r.version, current)
							? t(
									"Установленная версия новее опубликованной",
									"Installed version is newer than the published release",
								)
							: t("Установлена последняя версия Ploom", "Ploom is up to date"),
			);
		} catch {
			show(t("Не удалось проверить обновления", "Update check failed"));
		} finally {
			loading(false);
		}
	}
	useEffect(() => {
		if (p.automatic === "On") void check();
	}, []);
	useEffect(() => {
		document.documentElement.lang = ru ? "ru" : "en";
		document.documentElement.style.colorScheme =
			p.mode === "System" ? "light dark" : p.mode.toLowerCase();
	}, [p.mode, ru]);
	const labels = [
		"Стиль",
		"Тема",
		"Язык",
		"Акцент",
		"Масштаб",
		"Шрифт",
		"Эффекты",
		"Прозрачность",
		"Анимации",
		"Звуки",
		"Громкость",
		"Набор звуков",
		"Канал",
		"Автопроверка",
		"Сворачивать в трей при закрытии",
		"Обновлять подписки в фоне",
		"Режим Windows",
		"Переподключаться при сбое (до 3 попыток)",
	];
	const values: Record<string, string> = {
		System: "Системный",
		Light: "Светлая",
		Dark: "Тёмная",
		Iris: "Ирис",
		Mint: "Мята",
		Amber: "Янтарь",
		Mono: "Моноширинный",
		High: "Высокое",
		Low: "Низкое",
		On: "Вкл.",
		Off: "Выкл.",
		Soft: "Мягкий",
		Stable: "Стабильный",
		Beta: "Бета",
	};
	const [incoming, setIncoming] = useState("");
	useEffect(() => {
		if (!isTauri()) return;
		let alive = true,
			off: (() => void) | undefined;
		const receive = (urls: string[]) => {
			if (!alive) return;
			for (const raw of urls) {
				try {
					if (raw.length > 8192) continue;
					const u = new URL(raw),
						source = u.searchParams.get("url");
					if (
						u.protocol === "ploom:" &&
						u.hostname === "import" &&
						source &&
						new URL(source).protocol === "https:"
					) {
						setIncoming(source);
						nav(1);
						break;
					}
				} catch {
					/* Ignore unknown deep links. */
				}
			}
		};
		void onOpenUrl(receive)
			.then((fn) => {
				if (alive) off = fn;
				else fn();
			})
			.catch(() => {});
		void getCurrent()
			.then((urls) => receive(urls ?? []))
			.catch(() => {});
		return () => {
			alive = false;
			off?.();
		};
	}, []);
	useEffect(() => {
		if (page !== 4 || !android) return;
		let alive = true;
		let pending = false;
		const poll = async () => {
			if (pending || document.hidden) return;
			pending = true;
			await invoke<{ bytes: number[] }>("traffic_summary")
				.then((r) => {
					if (alive) setTotals(r.bytes);
				})
				.catch(() => {
					if (alive) setTotals(undefined);
				});
			pending = false;
		};
		void poll();
		const id = setInterval(poll, 5000);
		return () => {
			alive = false;
			clearInterval(id);
		};
	}, [page, android]);
	const icons = [House, Layers, Server, Settings, ChartLine];
	return (
		<main
			data-style={p.style}
			data-effects={p.effects}
			data-clear={p.transparency}
			data-motion={p.motion}
			style={
				{
					"--accent": { Mint: "#19745f", Amber: "#885219", Iris: "#6252bb" }[
						p.accent
					],
					fontSize: p.scale,
					fontFamily:
						p.font === "Mono" || p.style === "ASCII" ? "monospace" : undefined,
				} as React.CSSProperties
			}
		>
			{lanPrompt}
			<aside>
				<header>
					<img src={new URL("./logo.svg", import.meta.url).href} alt="" />
					Ploom
				</header>
				<nav>
					{pages.map((name, i) => {
						const Icon = icons[i];
						return (
							<button
								key={i}
								aria-current={page === i ? "page" : undefined}
								onClick={() => {
									setSubFilter("");
									nav(i);
									msg("");
								}}
							>
								<Icon size={19} />
								{name}
							</button>
						);
					})}
				</nav>
			</aside>
			<article
				className={page === 1 || page === 2 ? "library-layout" : undefined}
			>
				<div className="page-heading">
					<h1>{pages[page]}</h1>
					<button
						aria-label={t("Добавить подписку", "Add subscription")}
						onClick={() => menu.current?.showModal()}
					>
						<Plus />
					</button>
				</div>
				<dialog
					ref={menu}
					aria-label={t("Добавить подписку", "Add subscription")}
				>
					<form method="dialog">
						<button>{t("Закрыть", "Close")}</button>
					</form>
					{[
						["paste", t("Из буфера обмена", "From clipboard")],
						["url", t("По ссылке", "From URL")],
						...(android
							? [["camera", t("Сканировать QR-код", "Scan QR code")]]
							: []),
						["image", t("QR-код из изображения", "QR image")],
						["file", t("Из файла", "From file")],
						["manual", t("Вручную", "Manually")],
					].map(([key, label]) => (
						<button key={key} onClick={() => openImport(key)}>
							{label}
						</button>
					))}
				</dialog>
				{page === 0 ? (
					<>
						<section className="hero">
							{windows && tunnel !== "unavailable" && (
								<label>
									{t("Режим Windows", "Windows mode")}
									<select
										value={tunMode ? "tun" : systemProxy ? "system" : "local"}
										disabled={stopping || requesting}
										onChange={(event) =>
											set(
												"windowsMode",
												event.target.value === "tun"
													? "VPN / TUN"
													: event.target.value === "system"
														? "System Proxy"
														: "Local Proxy",
											)
										}
									>
										<option value="local">Local Proxy</option>
										<option value="system">System Proxy</option>
										<option value="tun">VPN / TUN</option>
									</select>
								</label>
							)}
							{windows && systemProxy && (
								<p>
									{t(
										"Некоторые приложения игнорируют системный прокси.",
										"Some applications ignore the system proxy.",
									)}
								</p>
							)}
							<button
								className="power"
								data-state={
									requesting ? (stopping ? "stopping" : "starting") : tunnel
								}
								aria-label={
									stopping
										? t("Отключить", "Disconnect")
										: t("Подключиться", "Connect")
								}
								disabled={requesting}
								onClick={() => void toggleTunnel()}
							>
								<Cloud size={54} />
							</button>
							<h2>
								{tunnel === "cleanup"
									? t("Завершение отключения…", "Finishing disconnect…")
									: probeMs !== undefined && online && !requesting && stopping
										? t(
												"Подключено · проверено HTTPS",
												"Connected · HTTPS verified",
											)
										: requesting && retry > 0
											? t("Переподключение", "Reconnecting")
											: requesting
												? stopping
													? t("Отключение…", "Disconnecting…")
													: t("Подключение…", "Connecting…")
												: tunnel === "local-process"
													? (systemProxy
															? t("Системный прокси", "System proxy")
															: t("Локальный прокси", "Local proxy")) +
														" · 127.0.0.1:" +
														proxyPort
													: tunnel === "tunnel-open"
														? t(
																"TUN открыт · связь не проверена",
																"TUN open · connectivity unverified",
															)
														: tunnel === "starting"
															? t("Подготовка", "Preparing")
															: tunnel === "error" || tunnel === "revoked"
																? t("Ошибка VPN", "VPN error")
																: t("Отключено", "Disconnected")}
							</h2>
							<p>
								{selectedServer
									? [
											selectedSub?.name,
											selectedServer.alias ?? selectedServer.name,
											selectedServer.protocol,
											selectedServer.diagnosis?.ms != null
												? "TCP " + selectedServer.diagnosis.ms + " ms"
												: "",
										]
											.filter(Boolean)
											.join(" · ")
									: t("Сервер не выбран", "No server selected")}
							</p>
							{selectedSub &&
								usage(selectedSub.traffic).remaining !== undefined && (
									<p>
										{t("Осталось байт", "Remaining bytes")} ·{" "}
										{usage(selectedSub.traffic).remaining}
									</p>
								)}
							{android && tunnel === "tunnel-open" && notificationMissing && (
								<button
									onClick={async () => {
										try {
											const { granted } = await invoke<{ granted: boolean }>(
												"request_vpn_notification",
											);
											if (!granted)
												msg(
													t(
														"Уведомления отключены. Доступ можно изменить в настройках Android.",
														"Notifications are disabled. You can change access in Android settings.",
													),
												);
										} catch {
											msg(
												t(
													"Не удалось запросить уведомления.",
													"Unable to request notifications.",
												),
											);
										}
									}}
								>
									{t("Разрешить уведомление VPN", "Allow VPN notification")}
								</button>
							)}
							{["local-process", "tunnel-open"].includes(tunnel) && (
								<div>
									<button
										disabled={probeBusy}
										onClick={async () => {
											if (
												!(await confirmLan(
													t(
														"Проверить HTTPS через выбранный сервер? Google получит IP выхода.",
														"Test HTTPS through this connection? Google will receive the exit IP.",
													),
												))
											)
												return;
											const epoch = probeEpoch.current;
											setProbeBusy(true);
											setProbeMs(undefined);
											try {
												const ms = await invoke<number>(
													android ? "tunnel_probe" : "proxy_probe",
												);
												if (epoch !== probeEpoch.current) return;
												setProbeMs(ms);
												msg("");
											} catch {
												msg(
													t(
														"Контрольный HTTPS-запрос не прошёл.",
														"HTTPS connection check failed.",
													),
												);
											} finally {
												setProbeBusy(false);
											}
										}}
									>
										{t("Проверить соединение", "Test connection")}
									</button>
									{probeMs !== undefined && (
										<p>
											{t("HTTPS через сервер", "HTTPS via provider")} ·{" "}
											{probeMs} ms
										</p>
									)}
								</div>
							)}
							{windows && !traffic && elapsed !== undefined && (
								<p>
									{t("Длительность сессии", "Session duration")} · {elapsed} s
								</p>
							)}
							{traffic && (
								<dl>
									<dt>
										{t(
											"Передано / получено за сессию",
											"Session upload / download",
										)}
									</dt>
									<dd>
										{traffic[0]} / {traffic[1]} B
									</dd>
									<dt>{t("Отправка / загрузка", "Upload / download speed")}</dt>
									<dd>
										{traffic[2]} / {traffic[3]} B/s
									</dd>
									<dt>{t("Длительность сессии", "Session duration")}</dt>
									<dd>{traffic[4]} s</dd>
								</dl>
							)}
							<output>{message}</output>
						</section>
						<div className="links">
							{[2, 1].map((i) => (
								<button key={i} onClick={() => nav(i)}>
									{pages[i]} ↗
								</button>
							))}
						</div>
						{library.subscriptions.length ? (
							<Servers ru={ru} />
						) : (
							<p>
								{t(
									"Добавьте подписку кнопкой +",
									"Use + to add your first subscription",
								)}
							</p>
						)}
					</>
				) : page === 4 ? (
					<section>
						<h2>
							{t("Локальные счётчики трафика", "Locally measured traffic")}
						</h2>
						{totals ? (
							<>
								<table>
									<thead>
										<tr>
											<th>{t("Период", "Period")}</th>
											<th>{t("Передано, байт", "Sent, bytes")}</th>
											<th>{t("Получено, байт", "Received, bytes")}</th>
										</tr>
									</thead>
									<tbody>
										{[
											t("Сегодня", "Today"),
											t("7 дней", "7 days"),
											t("30 дней", "30 days"),
										].map((label, i) => (
											<tr key={label}>
												<th>{label}</th>
												<td>{totals[i * 2]}</td>
												<td>{totals[i * 2 + 1]}</td>
											</tr>
										))}
									</tbody>
								</table>
								<button
									onClick={async () => {
										if (
											await confirmLan(
												t(
													"Очистить локальную статистику?",
													"Clear local statistics?",
												),
											)
										) {
											try {
												await invoke("clear_traffic");
												setTotals(
													(await invoke<{ bytes: number[] }>("traffic_summary"))
														.bytes,
												);
											} catch {
												setTotals(undefined);
											}
										}
									}}
								>
									{t("Очистить статистику", "Clear statistics")}
								</button>
							</>
						) : (
							<p>
								{t(
									"Нет данных счётчика этой платформы.",
									"No counter data for this platform.",
								)}
							</p>
						)}
					</section>
				) : page === 1 ? (
					<Subscriptions
						ru={ru}
						incoming={incoming}
						openServers={(id) => {
							setSubFilter(id);
							nav(2);
						}}
						consumed={() => setIncoming("")}
					/>
				) : page === 2 ? (
					<Servers ru={ru} initialSub={subFilter} />
				) : (
					<>
						<section>
							<input
								type="search"
								placeholder={t("Поиск настроек", "Search settings")}
								aria-label={t("Поиск настроек", "Search settings")}
								value={searchSettings}
								onChange={(e) => setSearchSettings(e.target.value)}
							/>
							{(
								[
									[
										t("Внешний вид", "Appearance"),
										[
											"style",
											"mode",
											"accent",
											"scale",
											"font",
											"effects",
											"transparency",
											"motion",
										],
									],
									[
										t("Приложение", "Application"),
										["language", "minimizeToTray"],
									],
									[
										t("Уведомления", "Notifications"),
										["sound", "volume", "soundset"],
									],
									[
										t("Подключение", "Connection"),
										["windowsMode", "reconnect"],
									],
									[t("Подписки", "Subscriptions"), ["backgroundSubscriptions"]],
									[t("Обновления", "Updates"), ["channel", "automatic"]],
								] as [string, (keyof typeof choices)[]][]
							).map(([title, keys]) => {
								const visible = keys.filter(
									(k) =>
										(windows ||
											![
												"windowsMode",
												"minimizeToTray",
												"backgroundSubscriptions",
											].includes(k)) &&
										[
											title,
											k,
											labels[Object.keys(choices).indexOf(k)],
											p[k],
											values[p[k]],
										]
											.join(" ")
											.toLowerCase()
											.includes(searchSettings.trim().toLowerCase()),
								);
								return (
									visible.length > 0 && (
										<fieldset key={title}>
											<legend>{title}</legend>
											{visible.map((k) => {
												const i = Object.keys(choices).indexOf(k);
												return (
													<label key={k}>
														<span id={`label-${k}`}>
															{ru
																? labels[i]
																: k === "minimizeToTray"
																	? "Minimize to tray on close"
																	: k === "backgroundSubscriptions"
																		? "Refresh subscriptions in background"
																		: k === "windowsMode"
																			? "Windows mode"
																			: k === "reconnect"
																				? "Reconnect after failure (up to 3 attempts)"
																				: k}
														</span>
														<select
															aria-labelledby={`label-${k}`}
															disabled={
																(k === "channel" && busy) ||
																(k === "windowsMode" &&
																	(stopping || requesting))
															}
															value={p[k]}
															onChange={(e) => {
																if (k === "channel") {
																	setHistory([]);
																	offer("");
																	show("");
																}
																set(k, e.target.value);
															}}
														>
															{choices[k].map((v) => (
																<option key={v} value={v}>
																	{ru ? (values[v] ?? v) : v}
																</option>
															))}
														</select>
													</label>
												);
											})}
										</fieldset>
									)
								);
							})}
							<button onClick={() => nav(0)}>
								{t("Подключение", "Connection")}
							</button>
							<button onClick={() => nav(2)}>
								{t("DNS и сеть", "DNS and network")}
							</button>
							<button onClick={() => nav(1)}>
								{t(
									"Подписки · безопасность и резервные копии",
									"Subscriptions · security and backups",
								)}
							</button>
						</section>
						<section>
							<h2>{t("Обновления", "Updates")}</h2>
							<button
								onClick={() =>
									void download(
										"ploom-settings.json",
										JSON.stringify({ version: 1, preferences: p }, null, 2),
									).catch(() => show(t("Ошибка экспорта", "Export failed")))
								}
							>
								{t("Экспорт настроек", "Export preferences")}
							</button>
							<p>
								Ploom {current} · {p.channel}
							</p>
							<p>
								{t("Последняя проверка", "Last checked")} ·{" "}
								{localStorage.getItem("ploom.lastCheck") ?? "—"}
							</p>
							<button disabled={busy} onClick={() => void check()}>
								{busy ? "…" : t("Проверить обновления", "Check for updates")}
							</button>
							<p role="status">{result}</p>
							{available &&
								isTauri() &&
								/Windows|Android/.test(navigator.userAgent) && (
									<button
										disabled={busy}
										onClick={async () => {
											loading(true);
											try {
												setDownloading(true);
												show(t("Загрузка", "Downloading"));
												const progress = new Channel<
													[string, number, number | null]
												>();
												progress.onmessage = ([phase, n, total]) => {
													setDownloading(phase === "download");
													show(
														phase === "verify"
															? t("Проверка подписи", "Verifying signature")
															: phase === "install"
																? t("Установка", "Installing")
																: t("Загрузка", "Downloading") +
																	" · " +
																	(total
																		? Math.floor((100 * n) / total) + "%"
																		: Math.ceil(n / 1024) + " KiB"),
													);
												};
												await invoke("install_update", {
													channel: p.channel,
													expected: available,
													progress,
												});
												show(
													t(
														"Ожидается подтверждение системы",
														"Awaiting system confirmation",
													),
												);
											} catch (error) {
												const detail = String(error);
												if (/Allow installation from Ploom/i.test(detail)) {
													show(
														t(
															"Разрешите установку из Ploom в настройках Android и нажмите «Обновить Ploom» ещё раз.",
															"Allow installs from Ploom in Android settings, then tap Update Ploom again.",
														),
													);
												} else if (
													/signer rejected|signature|unsigned/i.test(detail)
												) {
													show(
														t(
															"Установка остановлена: подпись обновления не прошла проверку.",
															"Installation stopped because the update signature could not be verified.",
														),
													);
												} else if (/Download canceled/i.test(detail)) {
													show(
														t(
															"Загрузка отменена. Можно повторить обновление.",
															"Download canceled. You can retry the update.",
														),
													);
												} else if (/Not enough storage|ENOSPC/i.test(detail)) {
													show(
														t(
															"Недостаточно места. Освободите память и повторите загрузку.",
															"Storage is full. Free some space and retry.",
														),
													);
												} else if (
													/Incomplete APK|Invalid APK|Invalid download size/i.test(
														detail,
													)
												) {
													show(
														t(
															"Файл APK неполный или повреждён. Повторите загрузку.",
															"The APK is incomplete or damaged. Download it again.",
														),
													);
												} else if (
													/Network or file read failed|Download HTTP/i.test(
														detail,
													)
												) {
													show(
														t(
															"Не удалось скачать APK. Проверьте сеть и повторите загрузку.",
															"Could not download the APK. Check the network and retry.",
														),
													);
												} else if (/Incompatible APK version/i.test(detail)) {
													show(
														t(
															"Пакет или версия не подходят для обновления.",
															"This package or version cannot update the installed app.",
														),
													);
												} else if (/signing is not configured/i.test(detail)) {
													show(
														t(
															"Эта сборка не настроена для подписанных обновлений.",
															"This build is not configured for signed updates.",
														),
													);
												} else {
													show(
														t(
															"Не удалось установить обновление. ",
															"Update failed. ",
														),
													);
												}
											} finally {
												setDownloading(false);
												loading(false);
											}
										}}
									>
										{t("Обновить Ploom", "Update Ploom")}
									</button>
								)}
							{android && downloading && (
								<button
									onClick={() =>
										invoke("cancel_download").catch(() =>
											show(
												t(
													"Не удалось отменить загрузку",
													"Could not cancel download",
												),
											),
										)
									}
								>
									{t("Отменить загрузку", "Cancel download")}
								</button>
							)}
							{android && available && !busy && (
								<button
									onClick={() =>
										invoke("open_update_browser", {
											expected: available,
										}).catch(() =>
											show(
												t(
													"Не удалось открыть браузер",
													"Could not open browser",
												),
											),
										)
									}
								>
									{t("Скачать APK через браузер", "Download APK in browser")}
								</button>
							)}
							<details>
								<summary>{t("История обновлений", "Update history")}</summary>
								{history.length === 0 && (
									<p>
										{t(
											"Проверьте обновления для выбранного канала.",
											"Check for updates on this channel.",
										)}
									</p>
								)}
								{history.map((r) => (
									<section key={r.version}>
										<strong>
											{r.version}{" "}
											{r.date && new Date(r.date).toLocaleDateString()}
										</strong>
										<p>{r.notes}</p>
									</section>
								))}
							</details>
							<details>
								<summary>{t("О приложении", "About Ploom")}</summary>
								{current} · Ploom · Apache-2.0 / GPL-3.0-or-later
							</details>
						</section>
					</>
				)}
			</article>
		</main>
	);
}
createRoot(document.getElementById("root")!).render(<App />);
