from typing import Any, Literal

from pydantic import Field

from src.i18n import DEFAULT_LOCALE, Locale
from src.models import CustomModel

MAX_AGENT_MESSAGE_CHARS = 4000
MAX_AGENT_HISTORY = 20

AgentRole = Literal["system", "user", "assistant"]


class AgentMessage(CustomModel):
    """One plain-text turn of the conversation the agent runs on."""

    role: AgentRole
    content: str = Field(min_length=1, max_length=MAX_AGENT_MESSAGE_CHARS)


class AgentRunRequest(CustomModel):
    """Request payload for one agent run."""

    messages: list[AgentMessage] = Field(min_length=1, max_length=MAX_AGENT_HISTORY)
    locale: Locale = DEFAULT_LOCALE


class AgentStatusResponse(CustomModel):
    """Whether the agent can run, and the limits it runs under."""

    configured: bool
    model: str
    prompt_version: str
    max_steps: int
    max_rows: int


class ArtifactColumn(CustomModel):
    """One column of a table artifact."""

    key: str
    label: str
    align: Literal["left", "right"] = "left"


class TableArtifact(CustomModel):
    """A table the agent produced from tool results.

    Rows are filled by the backend from the referenced tool results; the model
    only chooses which results to use, the title, and the column labels.
    """

    id: str
    type: Literal["table"] = "table"
    title: str
    columns: list[ArtifactColumn]
    rows: list[dict[str, Any]]
    note: str
    source_refs: list[str]


class ChartPoint(CustomModel):
    """One category and its value, as plotted."""

    name: str
    value: int | float
    emphasized: bool = False


class ChartSpec(CustomModel):
    """What to plot: one series, one axis."""

    kind: Literal["bar", "hbar"]
    category_label: str
    value_label: str
    series: list[ChartPoint]


class ChartArtifact(CustomModel):
    """A chart the agent produced from one tool result.

    Like a table, the plotted values are copied from the tool result; the
    model only chooses the result, the two columns, and the chart kind.
    """

    id: str
    type: Literal["chart"] = "chart"
    title: str
    chart: ChartSpec
    note: str
    source_refs: list[str]


Artifact = TableArtifact | ChartArtifact
