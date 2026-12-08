"""Worker가 임베딩할 사업 원문을 구성한다. content_hash의 EMBED_FIELDS와 같은 다섯 필드만 쓴다."""


def document_text(row):
    fields = row.get('source_fields') or {}
    parts = [('사업명', row.get('title')), ('서비스분야', fields.get('service_field')),
             ('서비스목적요약', fields.get('purpose_summary')),
             ('지원대상', row.get('target_description')), ('지원내용', row.get('benefit_description'))]
    return '\n'.join(f'{label}: {value}' for label, value in parts if value)
