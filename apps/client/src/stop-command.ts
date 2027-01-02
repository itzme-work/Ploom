export function stopCommand(state: string) {
	switch (state) {
		case "local-process":
			return "proxy_stop";
		case "starting":
		case "tunnel-open":
		case "cleanup":
			return "tunnel_stop";
		default:
			return undefined;
	}
}
