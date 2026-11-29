import asyncio

async def call_llm(prompt):
    await asyncio.sleep(2)
    return f"Result: {prompt}"


async def main():
    results = await asyncio.gather(
        call_llm("Question A"),
        call_llm("Question B"),
        call_llm("Question C")
    )

    print(results)


asyncio.run(main())