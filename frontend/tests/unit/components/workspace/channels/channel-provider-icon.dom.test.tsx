import { afterEach, expect, test } from "@rstest/core";
import { cleanup, render } from "@testing-library/react";

import { ChannelProviderIcon } from "@/components/workspace/channels/channel-provider-icon";

afterEach(cleanup);

test("renders QQ with caller-provided accessible label and styling", () => {
  const { getByRole } = render(
    <ChannelProviderIcon
      provider="QQ"
      role="img"
      aria-label="QQ"
      aria-hidden={false}
      className="size-8"
    />,
  );
  expect(getByRole("img", { name: "QQ" }).getAttribute("class")).toContain(
    "size-8",
  );
});

test("renders a generic fallback icon for unknown providers", () => {
  const { container } = render(<ChannelProviderIcon provider="unknown-provider" />);
  const icon = container.querySelector("svg");
  expect(icon).not.toBeNull();
  expect(icon?.getAttribute("aria-hidden")).toBe("true");
});
