import base64
import json
import os
from typing import Optional

from openai import OpenAI
from google.genai import types
from google.adk.agents import Agent, SequentialAgent, ParallelAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.models.lite_llm import LiteLlm
from google.adk.tools.tool_context import ToolContext
from .prompt import (
    STORY_WRITER_DESCRIPTION,
    STORY_WRITER_INSTRUCTION,
    FINAL_ASSEMBLER_DESCRIPTION,
    FINAL_ASSEMBLER_INSTRUCTION,
    page_illustrator_instruction,
    page_illustrator_description,
)

MODEL = LiteLlm(model="openai/gpt-4o")


# ══════════════════════════════════════════════
#  Callbacks — 진행 상황 표시
# ══════════════════════════════════════════════
def before_story_writer(
    callback_context: CallbackContext,
) -> Optional[types.Content]:
    print("\n📖 [진행 상황] 스토리 작성 중...")
    return None


def after_story_writer(
    callback_context: CallbackContext,
) -> Optional[types.Content]:
    title = callback_context.state.get("story_title", "제목 없음")
    print(f"✅ [진행 상황] 스토리 작성 완료! — \"{title}\"")
    return None


def make_before_illustrator_callback(page_number: int):
    def _callback(
        callback_context: CallbackContext,
    ) -> Optional[types.Content]:
        print(f"\n🎨 [진행 상황] 이미지 {page_number}/5 생성 중...")
        return None
    return _callback


def make_after_illustrator_callback(page_number: int):
    def _callback(
        callback_context: CallbackContext,
    ) -> Optional[types.Content]:
        print(f"✅ [진행 상황] 이미지 {page_number}/5 생성 완료!")
        return None
    return _callback


def before_parallel(
    callback_context: CallbackContext,
) -> Optional[types.Content]:
    print("\n🎨🎨🎨 [진행 상황] 5개 삽화 동시 생성 시작!")
    return None


def after_parallel(
    callback_context: CallbackContext,
) -> Optional[types.Content]:
    print("✅✅✅ [진행 상황] 5개 삽화 모두 생성 완료!")
    return None


def before_assembler(
    callback_context: CallbackContext,
) -> Optional[types.Content]:
    print("\n📝 [진행 상황] 동화책 최종 조립 중...")
    return None


def after_assembler(
    callback_context: CallbackContext,
) -> Optional[types.Content]:
    print("🎉 [진행 상황] 어린이 동화책 완성!")
    return None


# ══════════════════════════════════════════════
#  도구(Tool) — Story Writer
# ══════════════════════════════════════════════
async def save_story(
    tool_context: ToolContext,
    title: str,
    character_description: str,
    pages: str,
):
    """Save a structured children's story to the agent state.

    Args:
        title: The title of the storybook.
        character_description: A detailed visual description of the main character
                               in English. This will be prepended to every illustration
                               prompt for visual consistency.
        pages: A JSON string containing a list of 5 page objects.
               Each object must have page_number (int), text (str),
               and illustration_description (str).
    """
    pages_data = json.loads(pages)
    tool_context.state["story_title"] = title
    tool_context.state["character_description"] = character_description
    tool_context.state["story_pages"] = json.dumps(pages_data, ensure_ascii=False)

    return {
        "status": "success",
        "message": f"Story '{title}' saved with {len(pages_data)} pages. Character: {character_description[:80]}...",
    }


# ══════════════════════════════════════════════
#  도구(Tool) — Illustrator (공용)
# ══════════════════════════════════════════════
async def read_story(tool_context: ToolContext):
    """Read the saved story data (title + character + pages) from the agent state."""
    title = tool_context.state.get("story_title", "")
    character = tool_context.state.get("character_description", "")
    pages_json = tool_context.state.get("story_pages", "[]")
    pages = json.loads(pages_json)
    return {"title": title, "character_description": character, "pages": pages}


async def generate_illustration(
    tool_context: ToolContext,
    page_number: int,
    prompt: str,
):
    """Generate an illustration for a specific page using DALL-E and save it as an Artifact.

    Args:
        page_number: The page number (1-5) to generate an illustration for.
        prompt: A scene description for the illustration (setting, action, mood).
    """
    page_number = int(page_number)

    client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))

    character_desc = tool_context.state.get("character_description", "")

    safe_prompt = (
        "Children's book illustration, soft watercolor style, "
        "cute and friendly, no text or letters in the image. "
        f"Main character: {character_desc}. "
        f"Scene: {prompt}"
    )[:1000]

    try:
        response = client.images.generate(
            model="gpt-image-1",
            prompt=safe_prompt,
            n=1,
            quality="low",
            size="1024x1024",
            output_format="png",
        )
        image_bytes = base64.b64decode(response.data[0].b64_json)
        status = "generated"
    except Exception as e:
        print(f"❌ DALL-E 호출 실패 (page {page_number}): {e}")
        image_bytes = None
        status = "failed"

    filename = f"page_{page_number}_illustration.png"

    if image_bytes:
        artifact = types.Part(
            inline_data=types.Blob(
                mime_type="image/png",
                data=image_bytes,
            )
        )
        await tool_context.save_artifact(filename=filename, artifact=artifact)

    illustrations_json = tool_context.state.get("illustrations", "[]")
    illustrations = json.loads(illustrations_json)

    record = {
        "page_number": page_number,
        "filename": filename,
        "status": status,
    }

    illustrations = [i for i in illustrations if i["page_number"] != page_number]
    illustrations.append(record)
    illustrations.sort(key=lambda x: x["page_number"])

    tool_context.state["illustrations"] = json.dumps(illustrations, ensure_ascii=False)

    return {
        "status": status,
        "page_number": page_number,
        "filename": filename,
        "message": f"Page {page_number} illustration {status}.",
    }


# ══════════════════════════════════════════════
#  도구(Tool) — Final Assembler
# ══════════════════════════════════════════════
async def load_illustrations(tool_context: ToolContext):
    """Load the list of all generated illustrations from state."""
    illustrations_json = tool_context.state.get("illustrations", "[]")
    illustrations = json.loads(illustrations_json)
    return {"illustrations": illustrations}


# ══════════════════════════════════════════════
#  에이전트 정의
# ══════════════════════════════════════════════

# ① Story Writer Agent — 5페이지 동화 작성 → State에 저장
story_writer_agent = Agent(
    name="StoryWriterAgent",
    description=STORY_WRITER_DESCRIPTION,
    instruction=STORY_WRITER_INSTRUCTION,
    tools=[save_story],
    output_key="story_output",
    model=MODEL,
    before_agent_callback=before_story_writer,
    after_agent_callback=after_story_writer,
)

# ② Page Illustrator Agents (×5) — 각 페이지 삽화를 DALL-E로 생성 → Artifact 저장
page_illustrator_agents = []
for i in range(1, 6):
    page_agent = Agent(
        name=f"PageIllustrator_{i}",
        description=page_illustrator_description(i),
        instruction=page_illustrator_instruction(i),
        tools=[read_story, generate_illustration],
        output_key=f"illustrator_page_{i}_output",
        model=MODEL,
        before_agent_callback=make_before_illustrator_callback(i),
        after_agent_callback=make_after_illustrator_callback(i),
    )
    page_illustrator_agents.append(page_agent)

# ③ Parallel Agent — 5개 삽화를 동시에 생성
parallel_illustrator = ParallelAgent(
    name="ParallelIllustratorAgent",
    description="5개 페이지의 삽화를 동시에 생성하는 병렬 에이전트",
    sub_agents=page_illustrator_agents,
    before_agent_callback=before_parallel,
    after_agent_callback=after_parallel,
)

# ④ Final Assembler Agent — 텍스트 + 이미지를 합쳐 최종 동화책 출력
final_assembler_agent = Agent(
    name="FinalAssemblerAgent",
    description=FINAL_ASSEMBLER_DESCRIPTION,
    instruction=FINAL_ASSEMBLER_INSTRUCTION,
    tools=[read_story, load_illustrations],
    output_key="final_storybook",
    model=MODEL,
    before_agent_callback=before_assembler,
    after_agent_callback=after_assembler,
)

# ══════════════════════════════════════════════
#  Root Agent — Sequential Pipeline
#
#  [사용자 입력] → StoryWriter → ParallelIllustrator(×5) → FinalAssembler → [완성된 동화책]
# ══════════════════════════════════════════════
root_agent = SequentialAgent(
    name="StorybookPipeline",
    description="어린이 동화책을 작성하고, 5개 삽화를 동시에 생성한 뒤, 완성된 동화책을 출력하는 파이프라인",
    sub_agents=[story_writer_agent, parallel_illustrator, final_assembler_agent],
)
