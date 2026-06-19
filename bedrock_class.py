import boto3
import instructor
import asyncio
import aioboto3
import json
import re

def parse_malformed_function_call(text):
    """
    Tries to parse a potentially malformed JSON from LLM output.
    """
    try:
        # Basic JSON extraction
        json_match = re.search(r'(\{.*\})', text, re.DOTALL)
        if json_match:
            data = json.loads(json_match.group(1))
            return {"status": "success", "function_call": {"arguments": data}}
        return {"status": "error", "error": "No JSON found in text"}
    except Exception as e:
        return {"status": "error", "error": str(e)}

class Bedrock_API:
    def __init__(self, region_name='us-west-2'):
        self.region_name = region_name

    def instructor_call_llm(self,
                           model_id,
                           user_messages,
                           inf_params,
                           response_model,
                           user_additionalModelRequestFields_params={}):
        bedrock_client = boto3.client('bedrock-runtime', region_name=self.region_name)
        client = instructor.from_bedrock(bedrock_client)#creates a higher-level "instructor" client that wraps the existing Bedrock boto3 client to enable structured data extraction from LLM outputs.
        response, completion = client.chat.completions.create_with_completion( #this call sends a structured chat completetion request to an Amazon Bedrock model using an Instructor-based client that can pase model outputs into typed schema objects. 
            modelId=model_id,  # Use the passed model_id instead of hardcoded, specifies the bedrock foundation model to use for this request. 
            messages=user_messages, #supplies the input conversation history as a list of dicts each with "role" and "content"
            response_model=response_model,  #the response model is a Schema to verify the expected format
            inferenceConfig=inf_params, #contains parameters like temperature, top_p, max_token, sampling behavious and output length
            additionalModelRequestFields=user_additionalModelRequestFields_params,#optional dictionary for bedrock API request fields
            max_retries=0, #sets the client not to retry failures
        )
        return response, completion 
    #response if the full response object including meta data, token usage, and possibly the raw output
    #completion is the actually generated output, which is usually parsed by the response_model. 
    #instructor is used to extract structured data from LLMs 
    async def _try_instructor(self, model_id, user_messages, inf_params, response_model, user_additionalModelRequestFields_params):
        """Helper method for instructor calls"""
        json_to_send, Total_Response = await asyncio.to_thread( #calls the method in a nnon blocking way using the asyncio library because AWS bedrock SDK (boto3) and the instructor library do not natively support async calls. It runs in a seperate thread so that it doesn't block the async event loop.
            self.instructor_call_llm, #calls the bedrock runtime using an instructor client to perform a structed LLM completetion request, getting back a typed response and the full API response. 
            model_id=model_id, 
            user_messages=user_messages, 
            inf_params=inf_params, 
            response_model=response_model, 
            user_additionalModelRequestFields_params=user_additionalModelRequestFields_params
        )
        
        print(f"Instructor Request Took: {Total_Response['metrics']['latencyMs'] / 1000}s")
        usage = Total_Response['usage']
        print(f"Token Usage -> Input: {usage['inputTokens']}, Output: {usage['outputTokens']}, Total: {usage['totalTokens']}")
        
        return {
            "Tool_Call_Response": json_to_send.model_dump(), #model_dump converts the pydantic model/pydantic object into a python dictionary. 
            "Token_Usage": Total_Response['usage'], #token consumption data from the full API response
            "Time_Taken_In_Secs": Total_Response['metrics']['latencyMs'] / 1000, #API latency in seconds
            "Total_Response": Total_Response #The original Bedrock API output object
        }

    async def _try_native_converse(self, bedrock, model_id, user_messages, user_tool_config, inf_params, user_additionalModelRequestFields_params):
        """Helper method for native converse calls"""
        response_body = await bedrock.converse( #it calls the Amazon bedrock converse API asynchronously using the Bedrock client. 
            modelId=model_id,
            messages=user_messages,
            toolConfig=user_tool_config,
            inferenceConfig=inf_params, 
            additionalModelRequestFields=user_additionalModelRequestFields_params
        )
        
        messages_response = response_body['output']['message']['content'] #stores the content from bedrock as a JSON
        tool_call_response = None #to store content that uses tools
        answer = None #it is to store content that is only text
        
        for block in messages_response: #conditional statement to check each and every block from the message_response
            if 'text' in block:
                answer = block['text']  #stores the block if only text
            if "toolUse" in block: 
                tool_call_response = block['toolUse']['input'] #stores the block with the tool using details
        
        if tool_call_response is None: 
            result_res_json = parse_malformed_function_call(answer) #this function tries to parse the model's textual output into a structured JSON
            
            if result_res_json.get("status") == "success": #if parsing is successful
                proper_eval_json = result_res_json["function_call"] #extracts the function_call object from the parsed JSON, which contains the function name and it's arguements. 
            else:
                print(f"Error: {result_res_json['error']}")#logs the parsing error and raises an exception to indicate the tool call process failed. 
                raise NameError("Tool Call Failed.")
            
            tool_call_response = proper_eval_json['arguments'] #sets the tool_call_response to the arguments dict required to execute the called function/tool
        
        print(f"Native Request Took: {response_body['metrics']['latencyMs'] / 1000}s")
        usage = response_body['usage']
        print(f"Token Usage -> Input: {usage['inputTokens']}, Output: {usage['outputTokens']}, Total: {usage['totalTokens']}")
        
        return {
            "Tool_Call_Response": tool_call_response, #stores the json file that contains the details of the tool call
            "Token_Usage": response_body['usage'], #tokens consumed
            "Time_Taken_In_Secs": response_body['metrics']['latencyMs'] / 1000, #time taken in ms to receive the response body
            "Total_Response": response_body #the response object produced
        }

    async def call_llm(self,
                       model_id,
                       user_messages,
                       user_temperature=0.7, #sets creativity and randomness to 70%
                       user_top_p=0.9, #higher creativity 
                       user_max_tokens=512, #maximum number of tokens
                       user_additionalModelRequestFields_params={},
                       user_tool_config=None,
                       response_model=None,
                       system_prompt=None,
                       try_instructor_first=True,
                       step_id="None",
                       component_name="None",
                       new_question=False):
        
        response_body = None #By default, the response body is set to null

        try:
            session = aioboto3.Session() #used to created an asynchronous session object in aioboto3 which is an asynchronous wrapper around boto3 to interact with AWS services using asuncio
            async with session.client( #used to create a client session as aioboto3 for asynchronous AWS interactions.
                service_name="bedrock-runtime", 
                region_name=self.region_name
            ) as bedrock: #the client session that is created is represented by the object variable "bedrock"
                
                inf_params = {"temperature": user_temperature, "topP": user_top_p, "maxTokens": user_max_tokens} #parameters/settigns like temperature, top_p are stored in a dict

                converse_params = {
                    "modelId": model_id,
                    "messages": user_messages,
                    "inferenceConfig": inf_params,
                    "additionalModelRequestFields": user_additionalModelRequestFields_params
                }

                if system_prompt:
                    converse_params["system"] = [{"text": system_prompt}]

                if user_tool_config is None and response_model is None: #when both of the paramters are empty, a new response_body is generated from bedrock converse API
                    response_body = await bedrock.converse(**converse_params)
                else: #when both user_tool_config and response_model is not empty
                    print('going into tool') 
                    print(f"try_instructor_first: {try_instructor_first}")
                    
                    # Control execution order based on try_instructor_first
                    if try_instructor_first:
                        # Try Instructor first, fallback to native
                        try:
                            return await self._try_instructor(model_id, user_messages, inf_params, response_model, user_additionalModelRequestFields_params)
                        except Exception as e:
                            print(f'Instructor failed. Falling back to native converse.\nError: {e}')
                            return await self._try_native_converse(bedrock, model_id, user_messages, user_tool_config, inf_params, user_additionalModelRequestFields_params)
                    else:
                        # Try native first, fallback to instructor
                        try:
                            return await self._try_native_converse(bedrock, model_id, user_messages, user_tool_config, inf_params, user_additionalModelRequestFields_params)
                        except Exception as e:
                            print(f'Native converse failed. Falling back to instructor.\nError: {e}')
                            return await self._try_instructor(model_id, user_messages, inf_params, response_model, user_additionalModelRequestFields_params)
                
                # Handle regular response (no tools/structured output)
                answer = None
                reason = None
                tool_call_response = None

                if response_body['ResponseMetadata']['HTTPStatusCode'] == 200: 
                    print(f"Request Took: {response_body['metrics']['latencyMs'] / 1000}s")
                    usage = response_body['usage']
                    print(f"Token Usage -> Input: {usage['inputTokens']}, Output: {usage['outputTokens']}, Total: {usage['totalTokens']}")
                    
                    messages_response = response_body['output']['message']['content']
                    for block in messages_response:
                        if "reasoningContent" in block: 
                            reason = block["reasoningContent"]["reasoningText"]["text"]
                        elif "text" in block: 
                            answer = block["text"]
                        elif "toolUse" in block: 
                            tool_call_response = block["toolUse"]

                return {
                    "Answer": answer,
                    "Reasoning": reason, 
                    "Tool_Call_Response": tool_call_response, 
                    "Token_Usage": response_body['usage'], 
                    "Time_Taken_In_Secs": response_body['metrics']['latencyMs'] / 1000,
                    "Total_Response": response_body
                }

        except Exception as e:
            print("Error in Bedrock API:", str(e))
            if response_body:
                print("Response body:", response_body)
            
            return {
                "Error_In_BedrockAPI": str(e),
                "Total_Response": response_body
            }