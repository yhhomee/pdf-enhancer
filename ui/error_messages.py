"""User-facing diagnoses shared by the file preview and processing result."""


ENCRYPTED_PDF_MESSAGE = '暂不支持加密 PDF，请提供有权处理的未加密副本。'


def pdf_rejection_message(error: str) -> str | None:
    value = error.lower()
    if 'encrypted pdfs are not supported' in value:
        return ENCRYPTED_PDF_MESSAGE
    if 'pdf permissions do not allow copying and modification' in value:
        return '该 PDF 禁止复制或修改，无法处理。请提供有权处理的副本。'
    if 'pdf has no pages' in value:
        return '该 PDF 没有页面，请选择含页面的 PDF。'
    if 'input must be a pdf' in value:
        return '输入文件不是 PDF，请选择有效的 PDF 文件。'
    return None


ISSUE_MESSAGES = {
    'document_forms':'文档含表单。请取消双层 PDF，改选文本类格式。',
    'document_javascript':'文档含脚本或不支持的交互动作。请取消双层 PDF，改选文本类格式。',
    'document_attachments_signatures_layers':'文档含附件、签名或图层。请取消双层 PDF，改选文本类格式。',
    'named_destinations_subset':'文档含命名跳转目标。请在文件设置中选择保留完整文档。',
    'mixed_pages':'页面含混合内容或需要确认。请在“混合页处理”中选择“保留这些页”或“整页重新识别”。',
    'page_annotations':'旋转或裁切过的页面含批注。请在文件设置中排除这些页，或只导出文本类格式。',
    'page_widgets':'页面含表单控件。请取消双层 PDF，改选文本类格式。',
    'page_userunit':'页面使用非标准尺寸单位。请在文件设置中排除这些页。',
    'page_size':'页面尺寸异常。请在文件设置中排除这些页。',
    'page_scan_links':'扫描页含链接。请在文件设置中排除这些页，或只导出文本类格式。',
    'original_mode_replace_text':'仅 OCR 模式无法替换已有文字。请在“混合页处理”中选择“保留这些页”。',
    'rebuilt_page_references':'旋转或裁切的页面涉及跳转位置。请只导出文本类格式。',
    'page_pixel_budget':'页面像素过多。请在高级设置中调低自定义 DPI，或排除这些页。',
}


def issue_message(issue):
    code = issue['code']
    pages = '、'.join(map(str,issue['pages']))
    prefix = f'第 {pages} 页：' if pages else ''
    return prefix + ISSUE_MESSAGES.get(code, f'存在暂不支持的内容（{code}）')


def result_issues(result):
    return result.get('admission', {}).get('issues') or result.get('report', {}).get('issues')


def result_reason(result):
    issues = result_issues(result)
    if issues:
        return '\n'.join(issue_message(issue) for issue in issues)
    return error_message(result.get('error',''))


def error_message(error: str) -> str:
    value = error.lower()
    if 'choose a directory outside the application installation' in value:
        return '请将保存位置改到应用安装目录之外。'
    if 'missing packaged code fingerprint manifest' in value:
        return '应用文件缺失，请重新获取完整的应用程序。'
    if 'invalid packaged code fingerprint manifest' in value:
        return '应用文件校验失败，请重新获取完整的应用程序。'
    if any(reason in value for reason in ('input file changed since inspection',
                                          'input file changed during inspection',
                                          'input file changed during processing')):
        return '输入文件已变化，请重新选择并检查。'
    if 'output verification failed' in value or 'final pdf validation failed' in value:
        return 'PDF 文字层或页面校验未通过，请核对显示的页码和原因。'
    if 'all ocr pages failed' in value:
        return '需要识别的页面全部失败，未生成成品。请检查模型和页面内容后重试。'
    if 'ocr model missing' in value:
        return '本地 OCR 模型缺失或已改变。请检查项目环境和模型文件。'
    if 'max_page_pixels' in value:
        return ISSUE_MESSAGES['page_pixel_budget']
    if 'page range' in value:
        return '页码范围无效。请检查总页数，并按 1-3,5 的格式填写。'
    if 'running.lock' in value:
        if 'active process (pid ' in value: return '已有任务正在运行，工作目录暂时被占用。'
        return '无法确认工作目录的锁状态，请查看诊断记录。'
    if 'overwrite' in value or 'fileexists' in value: return '目标位置已存在，未覆盖；请重新处理或更换保存位置。'
    if 'encrypted' in value: return ENCRYPTED_PDF_MESSAGE
    if message := pdf_rejection_message(value): return message
    if 'permission' in value or 'denied' in value: return '无法读取或写入文件，请检查路径和权限。'
    if 'no space' in value: return '磁盘空间不足，请更换保存位置后重试。'
    return '处理未完成，请根据显示的原因调整后重试。'
