import { expect, it } from "vitest";
import { stopCommand } from "../src/stop-command";

it.each(["starting", "tunnel-open", "cleanup"])(
	"can retry TUN stop in %s",
	(state) => {
		expect(stopCommand(state)).toBe("tunnel_stop");
	},
);
it("keeps proxy and inactive states separate", () => {
	expect(stopCommand("local-process")).toBe("proxy_stop");
	for (const state of ["idle", "error", "revoked", "unavailable"])
		expect(stopCommand(state)).toBeUndefined();
});
