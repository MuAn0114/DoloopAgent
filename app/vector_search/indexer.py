"""Worker가 임베딩할 사업 원문을 구성한다."""


def document_text(row):
    basic = [(label, row.get(key)) for key,label in
      [('title','사업명'), ('organization','기관'), ('target_description','지원 대상'), ('benefit_description','지원 내용')]
    ]
    fields = row.get('source_fields') or {}
    extra = [(label, fields.get(key)) for key, label in [('purpose_summary','사업 목적'), ('selection_criteria','선정 기준'), ('service_field','분야')]]
    return '\n'.join(f'{label}: {value}' for label, value in basic + extra if value)
