from abc import ABC, abstractmethod
from typing import Any, Dict


class BaseTool(ABC):
    name: str
    description: str
    arg_name: str = "query"
    arg_description: str = "Search or execution input string."

    @abstractmethod
    def run(self, input: str) -> Any:
        pass

    def to_openai_schema(self) -> Dict[str, Any]:
        """Export tool definition as an OpenAI-compatible function calling JSON schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": {
                        self.arg_name: {
                            "type": "string",
                            "description": self.arg_description,
                        }
                    },
                    "required": [self.arg_name],
                },
            },
        }

    def __repr__(self):
        return f"Tool({self.name})"