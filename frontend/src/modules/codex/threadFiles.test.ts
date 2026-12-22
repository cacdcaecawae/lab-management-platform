import { strToU8, zipSync } from 'fflate'
import { expect, it } from 'vitest'
import { preview } from './threadFiles'

function docx(body: string) {
  const xml = '<w:document xmlns:w="word"><w:body>' + body + '</w:body></w:document>'
  return new Uint8Array(zipSync({ 'unrelated/image.png': new Uint8Array(200), 'word/document.xml': strToU8(xml) }))
}

it('reads Word paragraphs and cells as inert text and rejects excessive or invalid markup', () => {
  const document = docx('<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>波</w:t><w:t>场</w:t></w:r></w:p>' +
    '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>&lt;script&gt;</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
  expect(preview('报告.docx', document).paragraphs).toEqual([
    { text: '波场', heading: true }, { text: '<script>', rows: [['<script>']] },
  ])
  expect(() => preview('报告.docx', docx('<w:p>'))).toThrow()
  expect(() => preview('报告.docx', docx('<w:p><w:t>' + 'a'.repeat(3200000) + '</w:t></w:p>'))).toThrow()
})

it('keeps Word tabs, line breaks and paragraphs in cells without splitting formatted runs', () => {
  const file = docx('<w:p><w:pPr><w:tabs><w:tab/></w:tabs></w:pPr>' +
    '<w:r><w:t>12</w:t><w:tab/><w:t>34</w:t><w:br/><w:t>5</w:t></w:r><w:r><w:t>6</w:t></w:r></w:p>' +
    '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>12</w:t></w:r></w:p><w:p><w:r><w:t>34</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
  const result = preview('数据.docx', file)
  expect(result.text).toBe('12\t34\n56\n12\n34')
  expect(result.paragraphs?.[1]?.rows).toEqual([['12\n34']])
})

it('keeps uneven table rows intact and does not present a partial table as complete', () => {
  const bytes = (text: string) => new Uint8Array(strToU8(text))
  expect(preview('a.csv', bytes('标题\n1,"2,3",4')).rows).toEqual([['标题'], ['1', '2,3', '4']])
  expect(preview('gbk.csv', Uint8Array.of(0xd6, 0xd0, 0x2c, 0xce, 0xc4)).rows).toEqual([['中', '文']])
  expect(preview('b.tsv', bytes('0\t1\n'.repeat(40000)))).toMatchObject({ rows: null, truncated: true })
})
