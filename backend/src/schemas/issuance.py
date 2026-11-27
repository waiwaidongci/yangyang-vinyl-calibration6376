from pydantic import BaseModel, ConfigDict, Field, field_validator


class TallyItem(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    record_ref: str = Field(min_length=1, max_length=80)
    side: str = Field(min_length=1, max_length=1)
    total: int = Field(ge=0, le=10_000)

    @field_validator('side')
    @classmethod
    def _side(cls, value):
        value = value.upper()
        if value not in ('A', 'B'):
            raise ValueError('盘面必须是 A 或 B')
        return value


class TallyBatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    items: list[TallyItem] = Field(min_length=1, max_length=500)


class RecordItem(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    id: str = Field(min_length=1, max_length=80)
    needs_relisten: int = Field(ge=0, le=1)


class RecordBatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    items: list[RecordItem] = Field(min_length=1, max_length=1000)
