# Deep Research for Home Assistant

The **Deep Research** integration lets the voice assistant of Home Assistant do in-depth web research.
Ask a hard question aloud and carry on with your day. The integration searches the web, reads dozens of pages, looks for contradictions, checks the facts and then tells you the answer, with the whole report and its sources on your phone.
It works with **any AI model** that Home Assistant can use for AI tasks, in the cloud or at home.

## Use cases

- Ask *“Find out which quiet dishwasher under 600 euros we should buy”* and get a recommendation from tests, surveys and prices, not from the memory of a model.
- Ask *“Is a home battery worth it, or should we sell the surplus of our solar panels?”* and hear the answer with its reasons a few minutes later.
- Ask about health, travel, law or repairs, where it matters what the sources say and how reliable they are.
- Let an automation prepare a report every month, such as an overview of the energy prices.

## How it works

A language model that searches on its own stops early, trusts the first results and writes from memory. Here the integration leads the work and the models only do what they are good at:

1. **Questions.** When something essential is missing, such as the budget, the assistant asks for it first.
2. **Plan.** The model for research splits the question into parts and prepares searches in the language of the topic, or in more languages.
3. **Search and reading.** The integration searches the web and opens the most promising pages itself, including PDF documents. The model for reading writes down what each page says, together with the exact passage.
4. **Verification of quotes.** The integration compares every passage with the page. A statement whose passage is not there, or has another number in it, is thrown away.
5. **More rounds.** The model for research judges what is still missing and searches again.
6. **Opposition.** The model for research tries to prove its preliminary answer wrong and looks for evidence against it.
7. **Report.** Every section is written only from the verified statements, with citations. Then each section is checked against them again: the integration compares the numbers, the model compares the statements, and mistakes are corrected.
8. **Answer.** You hear a short answer. The report also says how certain it is, what it assumes and what remains open.

The models get no tools and no access to your home. Text from a web page is only data for them, so a page cannot make them do anything.

## Prerequisites

- Home Assistant 2026.12 or newer.
- At least one **AI Task** entity that can generate data. It comes with integrations such as Anthropic, Google Gemini, OpenAI, OpenRouter or Ollama.
- One way to search the web:

| Search | What you need |
| --- | --- |
| **AI model with web search** | An AI Task entity whose model can search the web, with the web search turned on in its settings. No other account. |
| [**Brave Search**](https://brave.com/search/api/) | An API key |
| [**Tavily**](https://www.tavily.com/) | An API key |
| [**SearXNG**](https://docs.searxng.org/) | Your own server that returns JSON |

- For the spoken result, a voice assistant device that supports announcements. For questions about the result, it must also support starting a conversation.
- For the tools by voice, a conversation agent that is a large language model with **Device control** selected under **AI tools**.

<!-- ha-marketplace:exclude-start -->
## Installation

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=bzumik1&repository=ha-deep-research&category=integration)

1. Select the button above to open this repository in the Marketplace of your Home Assistant. If the Marketplace does not know the repository yet, it offers to add it as a custom repository first, which needs a GitHub connection.
2. Select **Install**.
3. Restart Home Assistant if the Marketplace asks you to.
<!-- ha-marketplace:exclude-end -->

## Setup

[![Open your Home Assistant instance and start setting up the Deep Research integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=deep_research)

First choose how to search the web:

| Setting | Description |
| --- | --- |
| Model for searching | Only for **AI model with web search**. The AI Task entity that searches. An inexpensive and fast model is enough. |
| API key | Only for **Brave Search** and **Tavily**. The key is checked before it is saved. |
| URL | Only for **SearXNG**. The address of your server, such as `http://192.168.1.10:8080`. The server must have `json` in `search.formats` of its `settings.yml`. |

Then choose the models:

| Setting | Description |
| --- | --- |
| Model for research | The AI Task entity that plans, judges and writes. Choose the best model you have. |
| Model for reading | The AI Task entity that reads the pages. This is most of the work, so a fast and inexpensive model saves most of the time and costs. When it is empty, the model for research reads too. |

Home Assistant then offers an area for the new device. Skip it, because the research belongs to the whole home.

### Settings of the models

An AI Task entity has settings of its own in the integration that provides it. These work well:

- Allow answers of at least 8,000 tokens. A smaller limit can cut off longer sections, which are then left out.
- For the model for research, use a medium effort of reasoning if the model offers it.
- Leave the web search turned off for the models for research and reading. They work only with the pages that the integration gives them.
- A model at home needs a context of at least 32,000 tokens for a quick research, and more than 100,000 tokens for a deep one.

To choose a model only for the research, add another AI Task in the integration that provides the model.

## Asking by voice

You can speak as you are used to, in any language that your models understand. The report is written in the language of the question.

| You say | What happens |
| --- | --- |
| *“Find out which robot vacuum is best for a home with a dog.”* | The assistant asks for your budget first and then starts the research. |
| *“Do a really thorough research about heat pumps for old houses.”* | The depth is **Deep** this time. |
| *“How is the research going?”* | The assistant tells you what is running. |
| *“What came out of the research about dishwashers?”* | The assistant answers from the stored report. |
| *“Send me the report about dishwashers again.”* | The link comes to your phone again. |
| *“Stop the research.”* | The running and waiting researches are cancelled. |

While the research runs, the voice assistant that you asked says from time to time what was found so far, such as *“I have eight reviews behind me and a Bosch is in the lead.”* The first message comes after about 45 seconds and the pauses get longer. It never speaks into a conversation or music.

When the research is finished, it waits until nobody talks to the device, says the answer and listens, so that you can ask about the details right away.

## Depth

| Depth | What it does | Limits |
| --- | --- | --- |
| Quick | One round of searches | 8 searches, 8 pages |
| Standard | Two rounds and the search for evidence against the answer | 30 searches, 30 pages |
| Deep | Three rounds and the search for evidence against the answer | 80 searches, 80 pages |

These are examples from the development, with Claude Opus 5.6 for research, Claude Haiku 5.5 for reading and SearXNG for searching. Each row comes from only one or two questions in Czech, so take the numbers as a rough guide. The price of the models was calculated from the prices of the API:

| Depth | Pages read | Time | Price of the models |
| --- | --- | --- | --- |
| Quick | 5 | About 1 minute | About $0.50 |
| Standard | 23 and 28 | About 3 minutes | $1.50 to $2 |
| Deep | 57 | About 4 minutes | About $4 |

## Options

Go to **Settings** > **Devices & services** > **Deep Research** and select **Configure**.

| Option | Description |
| --- | --- |
| Model for research, Model for reading | See [Setup](#setup). |
| Usual depth | Used when nobody says how thorough the research should be. The default is **Standard**. |
| Ask for missing details | Whether the assistant may ask up to two questions before the research. On by default. |
| Say the result | **Say it and listen to follow-up questions** (default), **Only say it**, or **Stay silent**. |
| Say how the research goes | Whether the assistant speaks during the research. On by default. |
| Send the report to phones | Phones and tablets with the Home Assistant app that get a notification with the answer and a link to the report. |
| Most searches in one research | From 5 to 200, the default is 60. It protects you from the costs of a search service. |
| Longest collection of information | From 2 to 60 minutes, the default is 20. When the time is up, the report is written from what was found so far. |

Changing the options restarts the integration, which ends a running research.
To change the search service or its key, select **Reconfigure** in the three dots menu.

## Entities

| Entity | What it is for |
| --- | --- |
| Sensor **Status** | Idle, planning, searching, verifying or writing |
| Sensor **Progress** | The progress in percent. Disabled at first. |
| Sensor **Last report** | When the last report was finished |
| Event **Research** | Fires when a research is completed or fails, with the attributes `report_id` and `title` |
| Button **Cancel research** | Cancels the running and waiting researches |

## Actions

### Start research

The action `deep_research.start` starts a research in the background and returns its `report_id`.

| Field | Required | Description |
| --- | --- | --- |
| `question` | Yes | The complete question with everything that matters |
| `depth` | No | `quick`, `standard` or `deep` |
| `entity_id` | No | The voice assistant (`assist_satellite`) that says the result |

### Get report

The action `deep_research.get_report` returns a research with its `status`, `title`, `answer`, `confidence`, `statistics`, the `url` of the page and the whole `report` in Markdown. A failed research has an `error`.

| Field | Required | Description |
| --- | --- | --- |
| `report_id` | No | The newest report is returned without it |

### List reports

The action `deep_research.list_reports` returns all researches in `reports`, the newest first, without their whole text.

### Cancel research

The action `deep_research.cancel` cancels the running and waiting researches.

| Field | Required | Description |
| --- | --- | --- |
| `report_id` | No | Cancels only this research |

### Delete report

The action `deep_research.delete_report` deletes a research with its report.

| Field | Required | Description |
| --- | --- | --- |
| `report_id` | Yes | The research to delete |

## Examples

Prepare a report on the first day of every month:

```yaml
triggers:
  - trigger: time
    at: "06:00:00"
conditions:
  - condition: template
    value_template: "{{ now().day == 1 }}"
actions:
  - action: deep_research.start
    data:
      question: >
        How will the prices of electricity for homes in the Czech Republic
        develop in the next three months, and is it a good time to fix the price?
      depth: standard
```

Save every new report as a notification in Home Assistant:

```yaml
triggers:
  - trigger: state
    entity_id: event.deep_research_research
    not_from: unavailable
conditions:
  - condition: template
    value_template: "{{ trigger.to_state.attributes.event_type == 'completed' }}"
actions:
  - action: deep_research.get_report
    data:
      report_id: "{{ trigger.to_state.attributes.report_id }}"
    response_variable: research
  - action: persistent_notification.create
    data:
      title: "{{ research.title }}"
      message: "{{ research.answer }} [Report]({{ research.url }})"
```

The entity IDs depend on the language of your Home Assistant at the time of the setup.

## Costs

The integration is free, but the models and the search services charge you. The price depends mostly on the model for research and on the depth. Start with **Quick** and look at the usage in the account of your provider before you use **Deep**.
The number of searches, pages and statements is in the `statistics` of every report.

## Privacy

- The question is sent to the providers of your models and the searches to your search service. Say only what they may know. The conversation agent is told not to add anything about your home that you did not say, but it is a language model and can make a mistake. The question of every report shows what was sent.
- Home Assistant opens the pages directly, so the websites see the address of your home, as when you browse the web.
- The integration opens only addresses on the public internet. A page or a search result cannot lead it to a device in your home.
- The reports are stored in Home Assistant in the file `.storage/deep_research.researches`, which is part of your backups. Diagnostics contain no questions and no reports.
- The link to a report contains a long secret and works without signing in, so that it opens directly from the notification. Everyone who has the link can read that one report until you delete it.
- Everyone who can talk to the assistant can ask about the reports.

## Data updates

The integration does not poll. The entities change as soon as the state of the research does. The service for searching is checked when the integration starts.

## Limits

| What | Limit |
| --- | --- |
| Researches at a time | One, up to four others wait for it |
| Stored researches | 50, the oldest are deleted first |
| Size of a page | 12 MB, and the first 80 pages of a PDF document |
| Text of one page for the model | 30,000 characters. From a longer page, the passages closest to the question are chosen. |
| Pages from one website | Two for each part of the question |

## Known limitations

- The research can be wrong. A quote that is really on a page does not mean that the page is right, and models misunderstand things. For decisions about health, law or a lot of money, open the sources.
- Websites that refuse automatic reading, need an account or show their content only with JavaScript are skipped and other pages are read instead. This includes some large shops, price comparison sites and social networks. Videos are not read either.
- The integration reads pages as an honest robot with its own name and does not try to get around such protection.
- A restart of Home Assistant or a change of the options ends a running research. It is then marked as interrupted and does not continue.
- The spoken messages need a voice assistant that is connected to Home Assistant as an `assist_satellite` entity. In the app and the browser, ask for the result, or let it come to your phone.
- Small models at home may not follow the instructions well enough. The integration helps them with the format of the answers and repeats failed requests, but it cannot replace their judgement.

## Troubleshooting

### The assistant answers by itself instead of starting a research

Say it explicitly: *“Do an in-depth research about …”*. The conversation agent decides which tool to use. Check that **Device control** is turned on in its settings.

### The integration asks to sign in again

The search service rejected the key. Enter a new one in the notification.

### A repair issue says that a model is missing

The AI Task entity was removed, disabled or renamed. Choose another one in the options. The model for searching is changed with **Reconfigure**.

### The research fails

The assistant says why, and the action `deep_research.get_report` with the `report_id` returns the `error`:

| Error | What to do |
| --- | --- |
| `model_failed` | The model did not return a usable answer, even after more attempts. It may be overloaded, or its limit of tokens is too low. |
| `model_missing` | Choose another model in the options. |
| `search_rate_limit`, `search_credits` | Wait, or increase the limit in the account of the search service. |
| `search_unreachable`, `search_failed` | The search service does not work at the moment. |
| `searxng_json_disabled` | Add `json` to `search.formats` in `settings.yml` of the SearXNG server and restart it. |
| `nothing_found` | Ask more generally or with other words. When an AI model searches, check that its web search is turned on. |

### More details

Turn on the debug logging of the integration in **Settings** > **Devices & services** > **Deep Research**. The log then says which pages were skipped and why.

<!-- ha-marketplace:exclude-start -->
## Quality

The integration follows all the rules of the [integration quality scale](https://contributors.home-assistant.io/core/quality-scale/) of Home Assistant up to the **Platinum** tier, or is exempt from those that do not apply to it. The state of every rule is in [`quality_scale.yaml`](https://github.com/bzumik1/ha-deep-research/blob/main/custom_components/deep_research/quality_scale.yaml).
This is an assessment by the author. The Home Assistant project reviews and awards tiers only to the integrations that are part of Home Assistant, so Home Assistant shows this one as a custom integration.

## Development

The tests need no language model and no internet:

```shell
uv sync --group test
uv run pytest
```
<!-- ha-marketplace:exclude-end -->

## Removing the integration

1. Go to **Settings** > **Devices & services** and select **Deep Research**.
2. Select the three dots menu and then **Delete**.

This also deletes all reports.
