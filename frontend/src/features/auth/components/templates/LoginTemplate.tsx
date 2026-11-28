/** @file LoginTemplate.tsx @description Presentation and composition for LoginTemplate. */
"use client";
import { styled } from "@mui/material/styles";
import { Panel } from "@/components/atoms/Panel";
import { Header } from "@/components/molecules/Header";
import {
  EmailOtpForm,
  type EmailOtpFormProps,
} from "../organisms/EmailOtpForm";
const DataNotice = styled("details")(({ theme }) => ({
  marginTop: theme.spacing(2),
  fontSize: theme.typography.body2.fontSize,
}));

export const LoginTemplate = (props: EmailOtpFormProps) => (
  <Panel>
    <Header
      title="ログイン"
      description="招待制です。登録済みのメールアドレスへ確認コードを送ります。"
    />
    <EmailOtpForm {...props} />
    <DataNotice>
      <summary>面接データの取り扱い</summary>
      <p>
        メールアドレスはログインに使います。回答、評価履歴、下書きは、面接練習の再開や振り返りのために保存します。下書きは機能により7日または14日間利用でき、利用期限後も保存データが残る場合があります。
      </p>
      <p>
        AI評価や回答アシストを実行すると、生成に必要な回答や入力内容をAnthropic APIに送信します。第三者の個人情報や勤務先の機密情報は入力しないでください。
      </p>
      <p>
        問い合わせやデータの削除依頼は、招待元の管理者へご連絡ください。
      </p>
      <a href="https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data">
        Anthropic APIのデータ保存条件
      </a>
    </DataNotice>
  </Panel>
);
